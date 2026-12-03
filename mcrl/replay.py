"""MCRL replay v1. One local SQLite archive per run, with independently verifiable tick blocks."""
import hashlib
import json
import os
import sqlite3
import struct
import zlib
from pathlib import Path


VERSION = 1
BLOCK_TICKS = 64
# tick, decision, policy step, applied action, state flags, support, event flags, pose and velocity
PREFIX = "IQQHBhH8d"
JUMP, LAND, TARGET, CHECKPOINT, FINISH, FALL, TIMEOUT, CONTACT = (1 << i for i in range(8))


def canonical(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def encode(rows):
    previous = bytes(len(rows[0]))
    delta = bytearray()
    for row in rows:
        delta.extend(a ^ b for a, b in zip(row, previous))
        previous = row
    return zlib.compress(delta, 1), hashlib.sha256(b"".join(rows)).digest()


def decode(blob, digest, width, count):
    delta = zlib.decompress(blob)
    if not 1 <= count <= BLOCK_TICKS or len(delta) != width * count:
        raise ValueError("Invalid replay block size")
    previous = bytes(width)
    rows = []
    for offset in range(0, len(delta), width):
        previous = bytes(a ^ b for a, b in zip(delta[offset:offset+width], previous))
        rows.append(previous)
    if hashlib.sha256(b"".join(rows)).digest() != digest:
        raise ValueError("Replay checksum mismatch")
    return rows


class Recorder:
    def __init__(self, path):
        self.path = Path(path)
        # A writer may recover open episodes only after the previous writer has exited.
        self.lock = self.path.with_suffix(".writer.lock").open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.lock.close()
            raise RuntimeError(f"Replay archive already has a writer: {path}") from None
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS episodes (
                id INTEGER PRIMARY KEY, version INTEGER NOT NULL, header TEXT NOT NULL,
                outcome TEXT NOT NULL, ticks INTEGER NOT NULL DEFAULT 0, reward REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS blocks (
                episode INTEGER NOT NULL, first_tick INTEGER NOT NULL, count INTEGER NOT NULL,
                digest BLOB NOT NULL, data BLOB NOT NULL, PRIMARY KEY(episode,first_tick));
            CREATE TABLE IF NOT EXISTS highlights (
                episode INTEGER NOT NULL, label TEXT NOT NULL, PRIMARY KEY(episode,label));
        """)
        with self.db:
            self.db.execute("UPDATE episodes SET outcome='interrupted' WHERE outcome='open'")
        self.episode = None
        self.rows = []

    def begin(self, header):
        self.end("interrupted")
        geometry=header.get("geometry",{"name":header["track"]})
        surfaces={k:v for k,v in geometry.items() if k!="start"}
        self.course_hash=hashlib.sha256(canonical(surfaces).encode()).hexdigest()
        header={**header,"course_hash":self.course_hash}
        self.first_landing=None
        self.names = tuple(header["reward_names"])
        self.rider = header.get("rider_pose",False)
        self.layout = struct.Struct("<" + PREFIX + "d"*(len(self.names)+8*int(self.rider)))
        with self.db:
            cursor = self.db.execute("INSERT INTO episodes(version,header,outcome) VALUES(?,?,'open')",
                                     (VERSION, canonical(header)))
        self.episode = cursor.lastrowid
        self.tick = 0
        self.total = 0.
        return self.episode

    def append(self, decision, policy_step, frame, parts, events):
        self.tick += 1
        if self.first_landing is None and events & TARGET and events & LAND:
            self.first_landing=self.tick
        self.total += sum(parts.values())
        flags = int(frame["ground"]) | int(frame["sprint"]) << 1 | int(frame["collision"]) << 2
        self.rows.append(self.layout.pack(self.tick, decision, policy_step, frame["action"], flags,
                         frame["support"], events, *frame["pos"], frame["yaw"], frame["pitch"],
                         *frame["vel"], *(parts.get(k, 0.) for k in self.names),
                         *(frame["rider"] if self.rider else ())))
        # Commit the growing block and its counters before returning the confirmed tick.
        # A terminated process leaves the same independently verifiable v1 block on disk.
        data,digest = encode(self.rows)
        count = len(self.rows)
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO blocks VALUES(?,?,?,?,?)",
                            (self.episode,self.tick-count+1,count,digest,data))
            self.db.execute("UPDATE episodes SET ticks=?,reward=? WHERE id=?",
                            (self.tick,self.total,self.episode))
        if count == BLOCK_TICKS:
            self.rows.clear()

    def end(self, outcome):
        if self.episode is None:
            return
        with self.db:
            if self.first_landing is not None:
                previous=self.db.execute("""SELECT 1 FROM highlights h JOIN episodes e ON e.id=h.episode
                    WHERE json_extract(e.header,'$.course_hash')=? AND h.label LIKE 'first_landing@%' LIMIT 1""",
                    (self.course_hash,)).fetchone()
                if not previous:
                    self.db.execute("INSERT INTO highlights VALUES(?,?)",(self.episode,f"first_landing@{self.first_landing}"))
            if outcome == "finish":
                prior = self.db.execute("""SELECT MIN(ticks) FROM episodes WHERE outcome='finish'
                    AND json_extract(header,'$.course_hash')=?""", (self.course_hash,)).fetchone()[0]
                labels = ["first_success", "best_time"] if prior is None else ["best_time"] if self.tick < prior else []
                self.db.executemany("INSERT INTO highlights VALUES(?,?)", [(self.episode,k) for k in labels])
            self.db.execute("UPDATE episodes SET outcome=? WHERE id=?", (outcome,self.episode))
        self.episode = None
        self.rows.clear()

    def mark(self,episode,label):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO highlights VALUES(?,?)",(episode,label))

    def close(self):
        try:
            self.end("interrupted")
        finally:
            self.db.close()
            self.lock.close()


def read_episode(db, episode):
    # Pin a snapshot even when the viewer opens an episode that is still growing.
    db.execute("SAVEPOINT replay_read")
    try:
        return _read_snapshot(db,episode)
    finally:
        db.execute("RELEASE replay_read")


def _read_snapshot(db, episode):
    row = db.execute("SELECT version,header,outcome,ticks,reward FROM episodes WHERE id=?",(episode,)).fetchone()
    if row is None:
        raise ValueError(f"Unknown replay episode {episode}")
    version, header, outcome, total, reward = row
    if version != VERSION:
        raise ValueError(f"Unknown replay version {version}")
    header = json.loads(header)
    names = header["reward_names"]
    rider = header.get("rider_pose",False)
    layout = struct.Struct("<" + PREFIX + "d"*(len(names)+8*int(rider)))
    frames = []
    for first,count,digest,blob in db.execute(
            "SELECT first_tick,count,digest,data FROM blocks WHERE episode=? ORDER BY first_tick", (episode,)):
        if first != len(frames)+1:
            raise ValueError("Gap in replay")
        for raw in decode(blob, digest, layout.size, count):
            tick,decision,policy,action,flags,support,events,*values = layout.unpack(raw)
            if tick != len(frames)+1:
                raise ValueError("Replay tick mismatch")
            frames.append(dict(tick=tick,decision=decision,policy_step=policy,action=action,
                               ground=bool(flags&1),sprint=bool(flags&2),collision=bool(flags&4),
                               support=support,events=events,pos=values[:3],yaw=values[3],pitch=values[4],
                               vel=values[5:8],parts=dict(zip(names,values[8:]))))
            if rider:
                frames[-1]["rider"] = values[-8:]
    if len(frames) != total or abs(sum(sum(f["parts"].values()) for f in frames)-reward) > 1e-8:
        raise ValueError("Episode totals disagree with archive")
    return header, outcome, frames
