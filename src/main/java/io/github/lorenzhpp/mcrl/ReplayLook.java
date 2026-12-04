package io.github.lorenzhpp.mcrl;

import com.google.gson.JsonObject;
import com.mojang.authlib.GameProfile;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Base64;
import net.fabricmc.loader.api.FabricLoader;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.OtherClientPlayerEntity;
import net.minecraft.client.texture.NativeImage;
import net.minecraft.client.texture.NativeImageBackedTexture;
import net.minecraft.client.util.SkinTextures;
import net.minecraft.client.world.ClientWorld;
import net.minecraft.entity.Entity;
import net.minecraft.entity.EntityPose;
import net.minecraft.entity.decoration.ArmorStandEntity;
import net.minecraft.network.packet.s2c.play.WorldTimeUpdateS2CPacket;
import net.minecraft.util.Identifier;
import net.minecraft.world.GameRules;

/** Cosmetic state for the local spectator client. */
public final class ReplayLook {
    private static final Identifier SKIN = Identifier.of("mcrl", "studio_skin");
    private static SkinTextures skin;
    private static Entity camera;
    private static String shot = "wide";

    public record Motion(float phase, float stride, float bodyYaw, float tick) {}

    public static final class Ghost extends OtherClientPlayerEntity {
        private Motion motion;

        Ghost(ClientWorld world, GameProfile profile) { super(world,profile); }

        public Motion replayMotion() { return motion; }

        void replayMotion(Motion next) {
            motion = next;
            if (next != null) {
                setPose(isSneaking() ? EntityPose.CROUCHING : EntityPose.STANDING);
                prevHeadYaw = headYaw;
                setBodyYaw(next.bodyYaw());
                prevBodyYaw = next.bodyYaw();
            }
        }

        @Override public void tick() {
            // The archive clock owns the animated ghost's pose, even while playback is paused.
            if (motion == null) super.tick();
        }

        @Override public SkinTextures getSkinTextures() {
            return skin == null ? super.getSkinTextures() : skin;
        }
    }

    static boolean iris() { return FabricLoader.getInstance().isModLoaded("iris"); }

    static void apply(MinecraftClient mc, Bridge.Request job, boolean packetRecording)
            throws IOException, ReflectiveOperationException {
        JsonObject body = job.body();
        int time = body.get("time").getAsInt();
        String nextShot = body.get("shot").getAsString();
        if (time < 0 || time >= 24000 || (!nextShot.equals("wide") && !nextShot.equals("follow")))
            throw new IllegalArgumentException("Invalid replay scene");
        boolean hasSkin = body.has("skin") && !body.get("skin").isJsonNull();
        if (packetRecording && (hasSkin || nextShot.equals("follow")))
            throw new IllegalArgumentException("Skins and tracking shots require the native spectator profile");
        if (hasSkin) setSkin(mc,body.get("skin").getAsString(),body.get("slim").getAsBoolean());
        else clearSkin(mc);
        shot = nextShot;
        if (shot.equals("wide")) restoreCamera(mc);

        boolean usingShaders = false;
        if (iris()) {
            Class<?> type = Class.forName("net.irisshaders.iris.api.v0.IrisApi");
            Object api = type.getMethod("getInstance").invoke(null);
            if (body.has("shaders") && !body.get("shaders").isJsonNull()) {
                Object config = type.getMethod("getConfig").invoke(api);
                Class<?> configType = Class.forName("net.irisshaders.iris.api.v0.IrisApiConfig");
                boolean enabled = (boolean)configType.getMethod("areShadersEnabled").invoke(config);
                boolean requested = body.get("shaders").getAsBoolean();
                if (requested != enabled) configType.getMethod("setShadersEnabledAndApply",boolean.class)
                        .invoke(config,requested);
            }
            usingShaders = (boolean)type.getMethod("isShaderPackInUse").invoke(api);
        } else if (body.has("shaders") && !body.get("shaders").isJsonNull()) {
            throw new IllegalArgumentException("Open the Iris spectator profile to control shaders");
        }
        JsonObject result = new JsonObject();
        result.addProperty("iris",iris());
        result.addProperty("shaders_active",usingShaders);
        var server = mc.getServer();
        var spectator = mc.player.getUuid();
        server.execute(()->{
            try {
                var world = server.getOverworld();
                world.getGameRules().get(GameRules.DO_DAYLIGHT_CYCLE).set(false,server);
                world.setTimeOfDay(time);
                var player = server.getPlayerManager().getPlayer(spectator);
                player.networkHandler.sendPacket(new WorldTimeUpdateS2CPacket(world.getTime(),time,false));
                job.response().complete(result);
            } catch (Exception ex) { job.response().complete(Bridge.error(ex.toString())); }
        });
    }

    private static void setSkin(MinecraftClient mc,String encoded,boolean slim) throws IOException {
        if (encoded.length()>65536) throw new IllegalArgumentException("Skin PNG is too large");
        byte[] bytes = Base64.getDecoder().decode(encoded);
        if (bytes.length<24 || ByteBuffer.wrap(bytes).getLong()!=0x89504e470d0a1a0aL ||
                ByteBuffer.wrap(bytes).getInt(16)!=64 || ByteBuffer.wrap(bytes).getInt(20)!=64)
            throw new IllegalArgumentException("Choose a 64 by 64 Minecraft skin PNG");
        NativeImage image = NativeImage.read(bytes);
        clearSkin(mc);
        mc.getTextureManager().registerTexture(SKIN,new NativeImageBackedTexture(image));
        skin = new SkinTextures(SKIN,null,null,null,slim ? SkinTextures.Model.SLIM : SkinTextures.Model.WIDE,false);
    }

    private static void clearSkin(MinecraftClient mc) {
        if (skin != null) mc.getTextureManager().destroyTexture(SKIN);
        skin = null;
    }

    static void follow(MinecraftClient mc,Entity ghost) {
        if (!shot.equals("follow")) return;
        if (camera == null) camera = new ArmorStandEntity(mc.world,0,0,0);
        double x = ghost.getX()+5, y = ghost.getY()+1.3, z = ghost.getZ()-2.5;
        camera.refreshPositionAndAngles(x,y,z,63.435f,22f);
        camera.setHeadYaw(camera.getYaw());
        camera.prevX = camera.lastRenderX = x;
        camera.prevY = camera.lastRenderY = y;
        camera.prevZ = camera.lastRenderZ = z;
        camera.prevYaw = camera.getYaw();
        camera.prevPitch = camera.getPitch();
        if (mc.getCameraEntity()!=camera) mc.setCameraEntity(camera);
    }

    static void restoreCamera(MinecraftClient mc) {
        if (camera != null && mc.getCameraEntity()==camera) mc.setCameraEntity(mc.player);
        camera = null;
    }

    static void clear(MinecraftClient mc) {
        restoreCamera(mc);
        clearSkin(mc);
        shot = "wide";
    }
}
