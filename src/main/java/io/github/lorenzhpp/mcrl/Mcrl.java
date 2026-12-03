package io.github.lorenzhpp.mcrl;

import com.google.gson.*;
import java.nio.file.Files;
import java.util.*;
import java.util.concurrent.*;
import net.fabricmc.api.ClientModInitializer;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.gui.screen.TitleScreen;
import net.minecraft.entity.Entity;
import net.minecraft.entity.vehicle.BoatEntity;
import net.minecraft.registry.RegistryKeys;
import net.minecraft.resource.DataConfiguration;
import net.minecraft.server.integrated.IntegratedServer;
import net.minecraft.util.WorldSavePath;
import net.minecraft.util.hit.HitResult;
import net.minecraft.util.math.MathHelper;
import net.minecraft.util.math.Vec3d;
import net.minecraft.world.*;
import net.minecraft.world.gen.*;
import net.minecraft.world.level.LevelInfo;

public final class Mcrl implements ClientModInitializer {
    private static final String DISCIPLINE = System.getProperty("mcrl.discipline", "iceboat");
    private static final boolean PARKOUR = DISCIPLINE.equals("parkour");
    private static final int RATE = Integer.getInteger("mcrl.rate",20);
    private static final boolean VIEWER = DISCIPLINE.equals("replay");
    static final String WORLD = VIEWER ? "MCRL-Replay-v1" : PARKOUR ? "MCRL-Parkour-v1" : "MCRL-Iceboat-v1";
    private static Parkour parkour;
    private static long resetSeed;
    private static boolean spatial, grounded, vision;
    private static int parkourActionVersion = 1;
    private static float turnRate, cameraFrom, cameraTo;
    private static long cameraTurnStarted;
    private static final float MAX_TURN_ACCELERATION = 2.5f;
    private static final long RENDER_TURN_NANOS = TimeUnit.SECONDS.toNanos(1) / Math.max(1,RATE);
    private static int reachedPlatform, fallY;
    private static final boolean ENABLED = Boolean.getBoolean("mcrl.enabled");
    private static boolean booted, locked, serverRunning, clientRunning;
    private static IntegratedServer owner;
    private static int clientTicks, serverTicks, target, action, stepStart, stableTicks;
    private static long episode, serverTime;
    private static Course course;
    private static final Set<String> built = new HashSet<>();
    private static UUID mounted;
    private static CompletableFuture<UUID> spawn;
    private static Bridge.Request pending;
    private record ImageCapture(Bridge.Request job,JsonObject fields,int width,int height) {}
    private static ImageCapture pendingImage;
    private static JsonArray frames = new JsonArray();
    private static String end = "";
    private static long deadline;
    private static int limit;
    private static final double RANGE = 32;

    @Override public void onInitializeClient() {
        if (!PARKOUR && !VIEWER && !DISCIPLINE.equals("iceboat")) throw new IllegalArgumentException(DISCIPLINE);
        if (RATE < 20 || RATE > 120) throw new IllegalArgumentException("Expected 20..120 ticks/s");
        if (ENABLED) Bridge.listen(Integer.getInteger("mcrl.port", 47181));
    }

    private static void launch(MinecraftClient mc) {
        booted = true;
        mc.options.pauseOnLostFocus = false;
        if (RATE > 20) {
            mc.options.getEnableVsync().setValue(false);
            mc.options.getMaxFps().setValue(260);
        }
        if (PARKOUR) {
            mc.options.getAutoJump().setValue(false);
            mc.options.getSprintToggled().setValue(false);
            mc.options.getSneakToggled().setValue(false);
        }
        var loader = mc.createIntegratedServerLoader();
        if (Files.exists(mc.runDirectory.toPath().resolve("saves").resolve(WORLD).resolve("level.dat"))) {
            loader.start(WORLD, () -> mc.setScreen(new TitleScreen()));
            return;
        }
        var info = new LevelInfo(WORLD, VIEWER ? GameMode.SPECTATOR : PARKOUR ? GameMode.ADVENTURE : GameMode.CREATIVE, false, Difficulty.PEACEFUL, false,
                new GameRules(), DataConfiguration.SAFE_MODE);
        loader.createAndStart(WORLD, info, new GeneratorOptions(47181L, false, false),
                registries -> registries.get(RegistryKeys.WORLD_PRESET).getOrThrow(WorldPresets.FLAT)
                        .createDimensionsRegistryHolder(), mc.currentScreen);
    }

    private static boolean ready(MinecraftClient mc) {
        var server = mc.getServer();
        return server != null && !server.isRemote() && mc.player != null && mc.world != null &&
                server.getSavePath(WorldSavePath.ROOT).toAbsolutePath().normalize().getFileName().toString().equals(WORLD);
    }

    // Poll on the render thread even while the world is frozen. Never wait here for the server.
    public static void pump(MinecraftClient mc) {
        if (!ENABLED) return;
        if (!booted && mc.currentScreen instanceof TitleScreen && mc.getOverlay() == null) launch(mc);
        synchronized (Mcrl.class) {
            try {
                if (pending != null) {
                    if (!ready(mc) || System.nanoTime() > deadline) throw new IllegalStateException("World unavailable or tick deadline exceeded");
                    if (spawn != null) finishReset(mc);
                    else if (serverTicks == target && clientTicks == target && !serverRunning && !clientRunning) {
                        var reply = state(mc);
                        reply.addProperty("start", stepStart);
                        reply.add("frames", frames);
                        complete(reply);
                    }
                }
                if (pending == null) {
                    var job = Bridge.inbox.poll();
                    if (job != null) handle(mc, job);
                }
            } catch (Exception ex) {
                if (pending != null) complete(Bridge.error(ex.toString()));
                release(mc);
            }
        }
    }

    private static void handle(MinecraftClient mc, Bridge.Request job) {
        var body = job.body();
        String op = body.get("op").getAsString();
        try {
            if (VIEWER && !op.equals("HEALTH_CHECK") && !op.equals("_DISCONNECT")) {
                if (!ready(mc)) throw new IllegalStateException("Local viewer world unavailable");
                switch (op) {
                    case "VIEW_LOAD" -> Viewer.load(mc,job);
                    case "VIEW_FRAME" -> Viewer.display(mc,job);
                    case "VIEW_STYLE" -> Viewer.style(mc,job);
                    case "VIEW_ACTORS" -> job.response().complete(Viewer.visibleActors(mc,body.getAsJsonArray("ids")));
                    case "VIEW_CAPTURE" -> job.response().complete(Viewer.capture(mc,640,360));
                    case "VIEW_FLASHBACK" -> job.response().complete(Viewer.flashback(body.get("start").getAsBoolean()));
                    default -> throw new IllegalArgumentException("Unknown viewer operation");
                }
                return;
            }
            switch (op) {
                case "_DISCONNECT" -> { if (VIEWER) { Viewer.clear(mc); ReplayLook.clear(mc); } release(mc); return; }
                case "HEALTH_CHECK" -> {
                    var result = new JsonObject();
                    result.addProperty("ready", ready(mc));
                    result.addProperty("discipline", DISCIPLINE);
                    result.addProperty("world", WORLD);
                    result.addProperty("tick_rate",RATE);
                    result.addProperty("action_version", PARKOUR ? 2 : 1);
                    result.addProperty("observation_version", 1);
                    if (VIEWER) result.addProperty("iris",ReplayLook.iris());
                    job.response().complete(result);
                    return;
                }
                case "RESET" -> {
                    if (!ready(mc)) throw new IllegalStateException("Open the local MCRL world first");
                    String requested = body.has("discipline") ? body.get("discipline").getAsString() : "iceboat";
                    if (!DISCIPLINE.equals(requested)) throw new IllegalArgumentException("Wrong discipline: "+requested);
                    String track = body.get("track").getAsString();
                    var next = PARKOUR ? null : Course.named(track);
                    long seed = body.get("seed").getAsLong();
                    var layout = PARKOUR ? Parkour.named(track,seed) : null;
                    int maxTicks = body.get("limit").getAsInt();
                    if (maxTicks < 1 || maxTicks > 10000) throw new IllegalArgumentException("Invalid tick limit");
                    int actionVersion = PARKOUR && body.has("action_version") ? body.get("action_version").getAsInt() : 1;
                    if (actionVersion != 1 && actionVersion != 2)
                        throw new IllegalArgumentException("Unsupported Parkour action version");
                    release(mc);
                    parkourActionVersion = actionVersion;
                    owner = mc.getServer();
                    var server = owner;
                    var playerId = mc.player.getUuid();
                    course = next;
                    parkour = layout;
                    reachedPlatform = 0;
                    if (PARKOUR) fallY = layout.geometry().get("floor").getAsInt()-2;
                    resetSeed = seed;
                    String mode = body.has("mode") ? body.get("mode").getAsString() : "spatial";
                    vision = mode.equals("vision");
                    spatial = mode.equals("spatial") || vision;
                    if (PARKOUR) {
                        mc.options.hudHidden=vision;
                        if (vision) mc.options.setPerspective(net.minecraft.client.option.Perspective.FIRST_PERSON);
                    }
                    limit = maxTicks;
                    episode++;
                    stableTicks = 0;
                    clientTicks = serverTicks = target = 0;
                    end = "";
                    pending = job;
                    deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(45);
                    spawn = CompletableFuture.supplyAsync(() -> {
                        var world = server.getOverworld();
                        if (server.getTickManager().getTickRate() != RATE) server.getTickManager().setTickRate(RATE);
                        if (PARKOUR) {
                            if (layout.route()!=null || built.add(track)) layout.build(world);
                            var player = Objects.requireNonNull(server.getPlayerManager().getPlayer(playerId));
                            layout.reset(world,player,seed);
                            return playerId;
                        }
                        if (!built.contains(next.name())) {
                            next.build(world);
                            built.add(next.name());
                        }
                        return next.reset(world, Objects.requireNonNull(server.getPlayerManager().getPlayer(playerId)), seed);
                    }, server);
                    return;
                }
            }
            if (!locked || body.get("episode").getAsLong() != episode || !ready(mc))
                throw new IllegalStateException("Reset required or stale episode");
            switch (op) {
                case "OBSERVE", "GET_STATS" -> job.response().complete(state(mc));
                case "OBSERVE_IMAGE" -> {
                    if (!PARKOUR || !locked || clientTicks!=serverTicks || clientTicks!=target)
                        throw new IllegalStateException("Frame capture requires a frozen player");
                    var fields=new JsonObject();
                    fields.addProperty("tick",clientTicks);
                    pendingImage=new ImageCapture(job,fields,84,84);
                }
                case "SET_ACTION" -> {
                    action = readAction(body);
                    job.response().complete(state(mc));
                }
                case "STEP" -> {
                    if (!end.isEmpty()) throw new IllegalStateException("Episode ended");
                    int ticks = body.has("ticks") ? body.get("ticks").getAsInt() : 2;
                    if (ticks < 1 || ticks > 32) throw new IllegalArgumentException("ticks must be 1..32");
                    if (body.has("action")) action = readAction(body);
                    stepStart = clientTicks;
                    target = Math.min(limit, clientTicks + ticks);
                    frames = new JsonArray();
                    pending = job;
                    deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(15);
                }
                default -> throw new IllegalArgumentException("Unknown operation");
            }
        } catch (Exception ex) {
            job.response().complete(Bridge.error(ex.toString()));
        }
    }

    private static int readAction(JsonObject body) {
        int value = body.get("action").getAsInt();
        if (value < 0 || value > (PARKOUR ? 639 : 8)) throw new IllegalArgumentException("Invalid action");
        return value;
    }

    static void captureReplayFrame(Bridge.Request job,JsonObject fields) {
        pendingImage=new ImageCapture(job,fields,640,360);
    }

    public static synchronized void afterRender(MinecraftClient mc) {
        if (pendingImage==null) return;
        try {
            var result=Viewer.capture(mc,pendingImage.width(),pendingImage.height());
            pendingImage.fields().add("png",result.get("png"));
            pendingImage.job().response().complete(pendingImage.fields());
        } catch (Exception ex) {
            pendingImage.job().response().complete(Bridge.error(ex.toString()));
        } finally {
            pendingImage=null;
        }
    }

    private static void finishReset(MinecraftClient mc) {
        if (!spawn.isDone()) return;
        UUID expected = spawn.join();
        if (stableTicks < 12 || serverRunning || clientRunning) return;
        if (PARKOUR) {
            if (!mc.player.getUuid().equals(expected) || !parkour.atStart(mc.player,resetSeed)) return;
            grounded = true;
        } else if (!(mc.player.getVehicle() instanceof BoatEntity boat) || !boat.getUuid().equals(expected)) return;
        mounted = expected;
        locked = true;
        spawn = null;
        complete(state(mc));
    }

    private static void release(MinecraftClient mc) {
        if (owner != null) keys(mc, 0);
        locked = false;
        spawn = null;
        mounted = null;
        owner = null;
        action = 0;
        turnRate = 0;
        cameraTurnStarted = 0;
    }
    private static void complete(JsonObject result) {
        pending.response().complete(result);
        pending = null;
    }
    private static void keys(MinecraftClient mc, int value) {
        if (PARKOUR) {
            Parkour.keys(mc,value);
            return;
        }
        mc.options.forwardKey.setPressed(value == 1 || value == 5 || value == 6);
        mc.options.leftKey.setPressed(value == 2 || value == 5 || value == 7);
        mc.options.rightKey.setPressed(value == 3 || value == 6 || value == 8);
        mc.options.backKey.setPressed(value == 4 || value == 7 || value == 8);
    }

    public static synchronized boolean beforeClient(MinecraftClient mc) {
        if (owner == null) return true;
        if (locked && (clientTicks >= target || clientTicks != serverTicks)) return false;
        keys(mc, locked ? action : 0);
        if (PARKOUR && locked && mc.player != null) applyParkourTurn(mc);
        clientRunning = true;
        return true;
    }

    private static void applyParkourTurn(MinecraftClient mc) {
        float requested = Parkour.TURN[action >> 7];
        turnRate = parkourActionVersion == 2 ? turnRate +
                MathHelper.clamp(requested - turnRate, -MAX_TURN_ACCELERATION, MAX_TURN_ACCELERATION) : requested;
        if (turnRate == 0) return;
        long now = System.nanoTime();
        cameraFrom = renderParkourYaw(mc.player.getYaw(), now);
        mc.player.changeLookDirection(turnRate / .15, 0);
        cameraTo = mc.player.getYaw();
        cameraTurnStarted = now;
    }

    private static float renderParkourYaw(float yaw, long now) {
        if (cameraTurnStarted == 0 || now - cameraTurnStarted >= RENDER_TURN_NANOS) return yaw;
        float progress = (float)(now - cameraTurnStarted) / RENDER_TURN_NANOS;
        return MathHelper.lerpAngleDegrees(progress, cameraFrom, cameraTo);
    }

    public static synchronized float cameraYaw(Entity entity, float yaw) {
        // The vision policy samples a tick-aligned framebuffer, independent of trainer latency.
        if (!PARKOUR || !locked || vision || entity != MinecraftClient.getInstance().player) return yaw;
        return renderParkourYaw(yaw, System.nanoTime());
    }

    public static synchronized void afterClient(MinecraftClient mc) {
        if (!clientRunning) return;
        clientRunning = false;
        if (owner == null || mc.player == null) return;
        if (PARKOUR) {
            if (!locked) {
                if (spawn != null && spawn.isDone() && parkour.atStart(mc.player,resetSeed)) stableTicks++;
                else stableTicks = 0;
                return;
            }
            clientTicks++;
            var frame = parkour.sample(mc,action,spatial);
            boolean ground = frame.get("ground").getAsBoolean();
            int platform = frame.get("support").getAsInt();
            if ((parkour.movement() || !grounded) && ground && platform>=0 && platform!=reachedPlatform) {
                var route = parkour.route();
                if (route==null) {
                    if (platform==1) end="finish";
                } else {
                    boolean allowed = false;
                    for (int next : route.routes()[reachedPlatform]) if (next==platform) allowed=true;
                    if (!allowed) end="invalid";
                    else {
                        reachedPlatform=platform;
                        if (platform==route.platforms().length-1) end="finish";
                    }
                }
            }
            if (mc.player.getY() < fallY) end = "fall";
            else if (end.isEmpty() && clientTicks >= limit) end = "timeout";
            grounded = ground;
            frames.add(frame);
            if (!end.isEmpty()) target = clientTicks;
            return;
        }
        if (!(mc.player.getVehicle() instanceof BoatEntity boat)) return;
        if (!locked) {
            if (spawn != null && spawn.isDone() && !spawn.isCompletedExceptionally() &&
                    boat.getUuid().equals(spawn.getNow(null)) && boat.isOnGround() &&
                    boat.getVelocity().horizontalLengthSquared() < 1e-12) stableTicks++;
            else stableTicks = 0;
            return;
        }
        clientTicks++;
        frames.add(sample(mc, boat));
        if (!course.valid(boat.getX(),boat.getY(),boat.getZ())) end = "off_track";
        else if (course.along(boat.getX(), boat.getZ()) >= course.length()) end = "finish";
        else if (clientTicks >= limit) end = "timeout";
        if (!end.isEmpty()) target = clientTicks;
    }

    public static synchronized boolean beforeServer(IntegratedServer server) {
        if (server != owner) return true;
        if (locked && serverTicks >= clientTicks) return false;
        serverRunning = true;
        return true;
    }
    public static synchronized void afterServer(IntegratedServer server) {
        if (server != owner || !serverRunning) return;
        serverRunning = false;
        serverTime = server.getOverworld().getTime();
        if (locked) serverTicks++;
    }

    private static JsonObject state(MinecraftClient mc) {
        var boat = mc.player.getVehicle() instanceof BoatEntity vehicle ? vehicle : null;
        if (!PARKOUR && (boat == null || !boat.getUuid().equals(mounted))) throw new IllegalStateException("Boat lost");
        var reply = new JsonObject();
        reply.addProperty("episode", episode);
        reply.addProperty("tick", clientTicks);
        reply.addProperty("server_tick", serverTicks);
        reply.addProperty("world_time", serverTime);
        reply.addProperty("end", end);
        if (PARKOUR) {
            reply.addProperty("action_version", parkourActionVersion);
            if (clientTicks == 0) reply.add("geometry",parkour.geometry());
            reply.add("sample", parkour.sample(mc,action,spatial));
        } else {
            if (clientTicks == 0) {
                var geometry = Bridge.JSON.toJsonTree(course).getAsJsonObject();
                geometry.addProperty("floor", Course.FLOOR);
                geometry.addProperty("geometry_version", 1);
                geometry.addProperty("world_seed", 47181);
                reply.add("geometry",geometry);
            }
            reply.addProperty("length", course.length());
            reply.add("sample", sample(mc, boat));
        }
        return reply;
    }

    private static JsonObject sample(MinecraftClient mc, BoatEntity boat) {
        var s = new JsonObject();
        var v = boat.getVelocity();
        s.add("pos", Bridge.JSON.toJsonTree(new double[]{boat.getX(),boat.getY(),boat.getZ()}));
        s.add("vel", Bridge.JSON.toJsonTree(new double[]{v.x,v.y,v.z}));
        s.addProperty("yaw", boat.getYaw());
        s.addProperty("pitch", boat.getPitch());
        s.addProperty("ground", boat.isOnGround());
        s.addProperty("sprint", mc.player.isSprinting());
        s.addProperty("support", boat.isOnGround() ? 0 : -1);
        s.addProperty("action", action);
        var rider = mc.player;
        var rv = rider.getVelocity();
        s.add("rider", Bridge.JSON.toJsonTree(new double[]{rider.getX(),rider.getY(),rider.getZ(),
                rider.getYaw(),rider.getPitch(),rv.x,rv.y,rv.z}));
        s.addProperty("collision", boat.horizontalCollision);
        s.addProperty("along", course.along(boat.getX(), boat.getZ()));
        s.addProperty("valid", course.valid(boat.getX(),boat.getY(),boat.getZ()));
        var lidar = new JsonArray();
        Vec3d from = boat.getPos().add(0,.35,0);
        for (int angle = -90; angle <= 90; angle += 10) {
            double theta = Math.toRadians(boat.getYaw() + angle);
            var to = from.add(-Math.sin(theta) * RANGE, 0, Math.cos(theta) * RANGE);
            var hit = mc.world.raycast(new RaycastContext(from,to,RaycastContext.ShapeType.COLLIDER,
                    RaycastContext.FluidHandling.NONE,boat));
            lidar.add(hit.getType() == HitResult.Type.MISS ? RANGE : hit.getPos().distanceTo(from));
        }
        s.add("lidar", lidar);
        return s;
    }
}
