package io.github.lorenzhpp.mcrl;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.mojang.authlib.GameProfile;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.UUID;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.block.Block;
import net.minecraft.block.Blocks;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.option.Perspective;
import net.minecraft.client.texture.NativeImage;
import net.minecraft.client.util.ScreenshotRecorder;
import net.minecraft.entity.Entity;
import net.minecraft.entity.vehicle.BoatEntity;
import net.minecraft.entity.decoration.ArmorStandEntity;
import net.minecraft.entity.EquipmentSlot;
import net.minecraft.item.ItemStack;
import net.minecraft.item.Items;
import net.minecraft.network.packet.s2c.play.EntityPositionS2CPacket;
import net.minecraft.server.world.ServerWorld;
import net.minecraft.text.Text;
import net.minecraft.util.math.BlockPos;
import net.minecraft.world.GameMode;

/** Render archive poses only in the dedicated local spectator world. */
final class Viewer {
    private record Region(int[] bounds, Block block) {}
    private static List<Region> previous = List.of();
    private static final List<Entity> ghosts = new ArrayList<>();
    private static final int[] GHOST_COLORS = {0xb2f871,0x79bafa,0xffa46b,0xd3a6ff};
    private static final boolean packetRecording = FabricLoader.getInstance().isModLoaded("flashback")
            || FabricLoader.getInstance().isModLoaded("replaymod");
    // Access only on the integrated server thread. External recorders consume game packets.
    private static final List<Entity> packetActors = new ArrayList<>();

    static void clear(MinecraftClient mc) {
        if (mc.world!=null) for (Entity actor:ghosts) mc.world.removeEntity(actor.getId(),Entity.RemovalReason.DISCARDED);
        ghosts.clear();
        if (packetRecording && mc.getServer()!=null) mc.getServer().execute(()->{
            for (Entity actor:packetActors) actor.discard();
            packetActors.clear();
        });
    }

    private static Region region(JsonArray raw,Block material) {
        int[] box = Bridge.JSON.fromJson(raw,int[].class);
        if (box.length!=6) throw new IllegalArgumentException("Expected block bounds");
        long volume=1;
        for (int i=0;i<3;i++) {
            if (Math.abs((long)box[i])>4096 || Math.abs((long)box[i+3])>4096 || box[i+3]<box[i])
                throw new IllegalArgumentException("Invalid viewer region");
            volume*=1L+box[i+3]-box[i];
        }
        if (volume>8192 || box[1]<-64 || box[4]>319) throw new IllegalArgumentException("Viewer region too large");
        return new Region(box,material);
    }

    private static List<Region> geometry(JsonObject g) {
        var regions=new ArrayList<Region>();
        if (g.has("platforms")) {
            for (var raw:g.getAsJsonArray("platforms")) regions.add(region(raw.getAsJsonArray(),Blocks.SMOOTH_STONE));
            for (String key:new String[]{"wall","obstacle"})
                if (g.has(key) && g.getAsJsonArray(key).size()==6) regions.add(region(g.getAsJsonArray(key),Blocks.STONE));
        } else {
            int x=g.get("originX").getAsInt(), z=g.get("originZ").getAsInt();
            int dx=g.get("dx").getAsInt(), dz=g.get("dz").getAsInt();
            int w=g.get("halfWidth").getAsInt(), len=g.get("length").getAsInt(), y=g.get("floor").getAsInt();
            if (w<1 || w>16 || len<1 || len>200 || Math.abs(dx)+Math.abs(dz)!=1)
                throw new IllegalArgumentException("Invalid iceboat geometry");
            for (int lateral=-w-1;lateral<=w+1;lateral++) {
                int x1=x-4*dx+dz*lateral, z1=z-4*dz-dx*lateral;
                int x2=x+(len+5)*dx+dz*lateral, z2=z+(len+5)*dz-dx*lateral;
                int[] bounds={Math.min(x1,x2),y,Math.min(z1,z2),Math.max(x1,x2),y,Math.max(z1,z2)};
                regions.add(region(Bridge.JSON.toJsonTree(bounds).getAsJsonArray(),Blocks.BLUE_ICE));
                if (Math.abs(lateral)>w) {
                    bounds[1]=bounds[4]=y+1;
                    regions.add(region(Bridge.JSON.toJsonTree(bounds).getAsJsonArray(),Blocks.STONE));
                }
            }
        }
        if (regions.isEmpty() || regions.size()>64) throw new IllegalArgumentException("Invalid course size");
        return regions;
    }

    static void load(MinecraftClient mc,Bridge.Request job) {
        var regions=geometry(job.body().getAsJsonObject("geometry"));
        clear(mc);
        ReplayLook.restoreCamera(mc);
        mc.options.hudHidden=true;
        mc.options.setPerspective(Perspective.FIRST_PERSON);
        var server=mc.getServer();
        UUID playerId=mc.player.getUuid();
        server.execute(()->{
            try {
                ServerWorld world=server.getOverworld();
                for (var r:previous) Route.fill(world,r.bounds,Blocks.AIR);
                for (var r:regions) Route.fill(world,r.bounds,r.block);
                previous=regions;
                int x1=4096,z1=4096,x2=-4096,z2=-4096,y=-64;
                for (var r:regions) {
                    int[] b=r.bounds;
                    x1=Math.min(x1,b[0]); z1=Math.min(z1,b[2]); x2=Math.max(x2,b[3]); z2=Math.max(z2,b[5]); y=Math.max(y,b[4]);
                }
                double cx=(x1+x2+1)*.5,cz=(z1+z2+1)*.5;
                double setback=Math.max(9,Math.max(x2-x1,z2-z1)*.9);
                var p=server.getPlayerManager().getPlayer(playerId);
                p.changeGameMode(GameMode.SPECTATOR);
                p.teleport(world,cx+setback,y+1+setback*.65,cz,90,(float)Math.toDegrees(Math.atan(.65)));
                job.response().complete(new JsonObject());
            } catch (Exception ex) { job.response().complete(Bridge.error(ex.toString())); }
        });
    }

    static void style(MinecraftClient mc,Bridge.Request job) throws IOException, ReflectiveOperationException {
        ReplayLook.apply(mc,job,packetRecording);
    }

    static void display(MinecraftClient mc,Bridge.Request job) {
        JsonArray actors=job.body().getAsJsonArray("actors");
        if (!packetRecording) {
            JsonObject result=frame(mc,actors);
            if (job.body().has("capture") && job.body().get("capture").getAsBoolean())
                Mcrl.captureReplayFrame(job,result);
            else job.response().complete(result);
            return;
        }
        if (actors.size()>8) throw new IllegalArgumentException("Too many replay actors");
        var server=mc.getServer();
        server.execute(()->{
            try {
                var world=server.getOverworld();
                for (int i=0;i<actors.size();i++) {
                    var state=actors.get(i).getAsJsonObject();
                    double[] p=pose(state);
                    boolean spawn=i==packetActors.size();
                    Entity actor=spawn ? (state.get("boat").getAsBoolean() ? new BoatEntity(world,p[0],p[1],p[2]) :
                            new ArmorStandEntity(world,p[0],p[1],p[2])) : packetActors.get(i);
                    actor.refreshPositionAndAngles(p[0],p[1],p[2],(float)p[3],(float)p[4]);
                    actor.setHeadYaw((float)p[3]);
                    if (spawn) {
                        actor.setNoGravity(true);
                        actor.setInvulnerable(true);
                        actor.setCustomName(Text.literal("MCRL ghost "+(i+1)));
                        actor.setCustomNameVisible(true);
                        if (actor instanceof ArmorStandEntity stand)
                            stand.equipStack(EquipmentSlot.HEAD,new ItemStack(Items.PLAYER_HEAD));
                        if (!world.spawnEntity(actor)) throw new IllegalStateException("Could not spawn replay actor");
                        packetActors.add(actor);
                    }
                    world.getChunkManager().sendToOtherNearbyPlayers(actor,new EntityPositionS2CPacket(actor));
                }
                var result=new JsonObject();
                result.addProperty("actors",packetActors.size());
                result.add("ids",Bridge.JSON.toJsonTree(packetActors.stream().map(Entity::getId).toList()));
                job.response().complete(result);
            } catch (Exception ex) { job.response().complete(Bridge.error(ex.toString())); }
        });
    }

    private static JsonObject frame(MinecraftClient mc,JsonArray actors) {
        if (actors.size()>8) throw new IllegalArgumentException("Too many replay actors");
        if (actors.size()!=ghosts.size()) clear(mc);
        for (int i=0;i<actors.size();i++) {
            var pose=actors.get(i).getAsJsonObject();
            if (i>=ghosts.size()) {
                String label="Replay "+(i+1);
                Entity actor=pose.get("boat").getAsBoolean() ? new BoatEntity(mc.world,0,0,0) :
                        new ReplayLook.Ghost(mc.world,new GameProfile(UUID.nameUUIDFromBytes(label.getBytes(java.nio.charset.StandardCharsets.UTF_8)),label));
                actor.setId(-100000-i);
                actor.setNoGravity(true);
                actor.noClip=true;
                String caption=pose.has("label") ? pose.get("label").getAsString() : label;
                int color=pose.has("color") ? pose.get("color").getAsInt() : i;
                actor.setCustomName(Text.literal(caption).withColor(GHOST_COLORS[Math.floorMod(color,GHOST_COLORS.length)]));
                actor.setCustomNameVisible(pose.has("show_label") ?
                        pose.get("show_label").getAsBoolean() : actors.size()>1);
                mc.world.addEntity(actor);
                ghosts.add(actor);
            }
            Entity actor=ghosts.get(i);
            double[] p=pose(pose);
            actor.refreshPositionAndAngles(p[0],p[1],p[2],(float)p[3],(float)p[4]);
            actor.lastRenderX=actor.prevX=p[0]; actor.lastRenderY=actor.prevY=p[1]; actor.lastRenderZ=actor.prevZ=p[2];
            actor.prevYaw=(float)p[3]; actor.prevPitch=(float)p[4];
            actor.setHeadYaw((float)p[3]); actor.setBodyYaw((float)p[3]);
            actor.setSneaking(pose.has("sneak") && pose.get("sneak").getAsBoolean());
            if (actor instanceof ReplayLook.Ghost ghost) ghost.replayMotion(motion(pose));
        }
        if (!ghosts.isEmpty()) ReplayLook.follow(mc,ghosts.getFirst());
        var result=new JsonObject();
        result.addProperty("actors",ghosts.size());
        return result;
    }

    private static double[] pose(JsonObject state) {
        double[] pose=Bridge.JSON.fromJson(state.get("pose"),double[].class);
        if (pose.length!=5 || !Arrays.stream(pose).allMatch(Double::isFinite))
            throw new IllegalArgumentException("Invalid actor pose");
        return pose;
    }

    private static ReplayLook.Motion motion(JsonObject state) {
        if (!state.has("motion")) return null;
        var motion = state.getAsJsonObject("motion");
        return new ReplayLook.Motion(motionValue(motion,"phase"),motionValue(motion,"stride"),
                motionValue(motion,"body_yaw"),motionValue(motion,"tick"));
    }

    private static float motionValue(JsonObject motion,String key) {
        float value = motion.get(key).getAsFloat();
        if (!Float.isFinite(value)) throw new IllegalArgumentException("Invalid replay motion");
        return value;
    }

    static JsonObject capture(MinecraftClient mc,int width,int height) throws java.io.IOException {
        if (width<16 || width>640 || height<16 || height>360) throw new IllegalArgumentException("Invalid frame size");
        try (var raw=ScreenshotRecorder.takeScreenshot(mc.getFramebuffer()); var scaled=new NativeImage(width,height,false)) {
            raw.resizeSubRectTo(0,0,raw.getWidth(),raw.getHeight(),scaled);
            var result=new JsonObject();
            result.addProperty("png",Base64.getEncoder().encodeToString(scaled.getBytes()));
            return result;
        }
    }

    static JsonObject visibleActors(MinecraftClient mc,JsonArray ids) {
        int present=0;
        for (var id:ids) if (mc.world.getEntityById(id.getAsInt())!=null) present++;
        var result=new JsonObject();
        result.addProperty("present",present);
        return result;
    }

    static JsonObject flashback(boolean start) throws ReflectiveOperationException, IOException {
        if (!FabricLoader.getInstance().isModLoaded("flashback"))
            throw new IllegalStateException("Start the replay client with Flashback");
        // Keep the training mod free of a hard dependency on the optional recorder.
        Class<?> api=Class.forName("com.moulberry.flashback.Flashback");
        var recorder=api.getField("RECORDER");
        Path directory=(Path)api.getMethod("getReplayFolder").invoke(null);
        if (start==(recorder.get(null)!=null))
            throw new IllegalStateException(start ? "Flashback is already recording" : "Flashback is idle");
        if (start) {
            api.getMethod("startRecordingReplay").invoke(null);
            if (recorder.get(null)==null) throw new IllegalStateException("Flashback did not start recording");
        } else {
            Files.createDirectories(directory);
            Object config=api.getMethod("getConfig").invoke(null);
            var quicksave=config.getClass().getField("quicksave");
            boolean previousValue=quicksave.getBoolean(config);
            try {
                quicksave.setBoolean(config,true);
                api.getMethod("finishRecordingReplay").invoke(null);
            } finally { quicksave.setBoolean(config,previousValue); }
        }
        var result=new JsonObject();
        result.addProperty("directory",directory.toString());
        return result;
    }
}
