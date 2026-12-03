package io.github.lorenzhpp.mcrl;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import org.slf4j.LoggerFactory;

/** One socket owns one episode. No client-supplied commands, file paths or bind addresses. */
final class Bridge {
    record Request(JsonObject body, CompletableFuture<JsonObject> response) {}
    static final BlockingQueue<Request> inbox = new LinkedBlockingQueue<>();
    static final Gson JSON = new Gson();

    static void listen(int port) {
        Thread.ofPlatform().daemon().name("mcrl-loopback").start(() -> {
            try (var listener = new ServerSocket(port, 1, InetAddress.getByName("127.0.0.1"))) {
                while (!listener.isClosed()) {
                    try (Socket socket = listener.accept()) {
                        socket.setTcpNoDelay(true);
                        session(socket);
                    } catch (Exception ex) {
                        LoggerFactory.getLogger("mcrl").warn("Trainer connection ended: {}", ex.toString());
                    } finally {
                        JsonObject end = new JsonObject();
                        end.addProperty("op", "_DISCONNECT");
                        inbox.add(new Request(end, new CompletableFuture<>()));
                    }
                }
            } catch (IOException ex) {
                LoggerFactory.getLogger("mcrl").error("Could not start training bridge", ex);
            }
        });
    }

    private static void session(Socket socket) throws Exception {
        var input = new DataInputStream(new BufferedInputStream(socket.getInputStream()));
        var output = new DataOutputStream(new BufferedOutputStream(socket.getOutputStream()));
        long lastId = -1;
        JsonObject previous = null;
        JsonObject cached = null;
        while (true) {
            int length;
            try { length = input.readInt(); } catch (EOFException end) { return; }
            if (length < 2 || length > 66560) throw new IOException("Invalid request length");
            byte[] data = new byte[length];
            input.readFully(data);
            var body = JsonParser.parseString(new String(data, StandardCharsets.UTF_8)).getAsJsonObject();
            if (length > 8192 && !"VIEW_STYLE".equals(body.get("op").getAsString()))
                throw new IOException("Invalid request length for this operation");
            long id = body.get("id").getAsLong();
            JsonObject reply;
            if (body.get("v").getAsInt() != 1 || id < 0 || id < lastId ||
                    (id == lastId && !body.equals(previous)) || body.get("op").getAsString().startsWith("_")) {
                reply = error("Invalid protocol version, request ID or operation");
            } else if (id == lastId) {
                reply = cached;
            } else {
                var job = new Request(body, new CompletableFuture<>());
                inbox.add(job);
                reply = job.response().get(60, TimeUnit.SECONDS);
                previous = body;
                cached = reply;
                lastId = id;
            }
            reply.addProperty("id", id);
            reply.addProperty("v", 1);
            byte[] payload = JSON.toJson(reply).getBytes(StandardCharsets.UTF_8);
            output.writeInt(payload.length);
            output.write(payload);
            output.flush();
        }
    }

    static JsonObject error(String message) {
        var result = new JsonObject();
        result.addProperty("error", message);
        return result;
    }
}
