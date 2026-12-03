package io.github.lorenzhpp.mcrl;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import java.util.Random;
import net.minecraft.block.Block;
import net.minecraft.block.Blocks;
import net.minecraft.client.MinecraftClient;
import net.minecraft.client.network.ClientPlayerEntity;
import net.minecraft.server.network.ServerPlayerEntity;
import net.minecraft.server.world.ServerWorld;
import net.minecraft.util.hit.HitResult;
import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Box;
import net.minecraft.util.math.Vec3d;
import net.minecraft.world.GameMode;
import net.minecraft.world.RaycastContext;

/** Axis-aligned full-block MVP courses. All coordinates in geometry are inclusive block bounds. */
record Parkour(String name, int origin, int width, int edge, int gap, boolean movement, Route route) {
    static final int FLOOR = 196;
    static final int[] TURN = {0, -5, 5, -15, 15};

    Parkour(String name,int origin,int width,int edge,int gap,boolean movement) {
        this(name,origin,width,edge,gap,movement,null);
    }
    static Parkour named(String name,long seed) {
        if (name.matches("stage-[1-9]")) {
            int stage = name.charAt(6)-'0';
            return new Parkour(name,0,0,0,0,stage==1,Route.generate(stage,seed));
        }
        return switch (name) {
            case "jump_chain" -> new Parkour(name,0,0,0,0,false,Route.jumpChain(seed,0));
            case "jump_chain_validation" -> new Parkour(name,0,0,0,0,false,Route.jumpChain(seed,1));
            case "jump_chain_test" -> new Parkour(name,0,0,0,0,false,Route.jumpChain(seed,2));
            case "movement" -> new Parkour(name, 0, 4, 5, 0, true);
            case "first_jump" -> new Parkour(name, 20, 3, 5, 2, false);
            case "jump_validation" -> new Parkour(name, 40, 2, 6, 2, false);
            case "jump_test" -> new Parkour(name, 60, 3, 7, 2, false);
            default -> throw new IllegalArgumentException("Unknown parkour course " + name);
        };
    }

    int target() { return edge + gap + 1; }
    double startX(long seed) { return route==null ? origin + .5 + (new Random(seed).nextDouble() - .5) * .8 : route.start()[0]; }
    double startZ() { return route==null ? .5 : route.start()[2]; }
    JsonObject geometry() {
        if (route!=null) return route.geometry(name);
        var result = Bridge.JSON.toJsonTree(this).getAsJsonObject();
        result.addProperty("floor", FLOOR);
        result.addProperty("world_seed", 47181);
        result.addProperty("geometry_version", 1);
        result.add("platforms", Bridge.JSON.toJsonTree(new int[][]{
                {origin-width, FLOOR, -4, origin+width, FLOOR, edge},
                {origin-width, FLOOR, target(), origin+width, FLOOR, target()+5}}));
        result.add("wall", Bridge.JSON.toJsonTree(new int[]{origin-width-1,FLOOR+1,-4,origin-width-1,FLOOR+2,edge}));
        return result;
    }
    void build(ServerWorld world) {
        if (route!=null) {
            route.build(world);
            return;
        }
        for (int x = origin-width; x <= origin+width; x++)
            for (int z = -4; z <= target()+5; z++)
                if (z <= edge || z >= target())
                    world.setBlockState(new BlockPos(x,FLOOR,z), Blocks.SMOOTH_STONE.getDefaultState(), Block.NOTIFY_LISTENERS);
        for (int z = -4; z <= edge; z++)
            for (int y = FLOOR+1; y <= FLOOR+2; y++)
                world.setBlockState(new BlockPos(origin-width-1,y,z), Blocks.STONE.getDefaultState(), Block.NOTIFY_LISTENERS);
    }
    void reset(ServerWorld world, ServerPlayerEntity player, long seed) {
        player.changeGameMode(GameMode.ADVENTURE);
        player.stopRiding();
        player.clearStatusEffects();
        player.setHealth(player.getMaxHealth());
        player.getHungerManager().setFoodLevel(20);
        player.setSprinting(false);
        player.fallDistance = 0;
        player.teleport(world, startX(seed), FLOOR+1, startZ(), 0, 0);
        player.setVelocity(Vec3d.ZERO);
        player.velocityModified = true;
    }
    boolean atStart(ClientPlayerEntity p, long seed) {
        return p.isOnGround() && Math.abs(p.getX()-startX(seed)) < 1e-4 &&
                Math.abs(p.getY()-FLOOR-1) < 1e-5 && Math.abs(p.getZ()-startZ()) < 1e-4 &&
                p.getVelocity().horizontalLengthSquared() < 1e-12;
    }
    static void keys(MinecraftClient mc, int action) {
        var o = mc.options;
        o.forwardKey.setPressed((action & 1) != 0);
        o.backKey.setPressed((action & 2) != 0);
        o.leftKey.setPressed((action & 4) != 0);
        o.rightKey.setPressed((action & 8) != 0);
        o.sprintKey.setPressed((action & 16) != 0);
        o.jumpKey.setPressed((action & 32) != 0);
        o.sneakKey.setPressed((action & 64) != 0);
    }
    private int support(MinecraftClient mc) {
        var p = mc.player;
        if (!p.isOnGround()) return -1;
        Box feet = p.getBoundingBox().expand(-1e-7, 0, -1e-7);
        if (route!=null) {
            for (int id=0;id<route.platforms().length;id++) {
                var b = route.platforms()[id];
                if (Math.abs(feet.minY-b[4]-1)>1e-5 || feet.maxX<=b[0] || feet.minX>=b[3]+1 ||
                        feet.maxZ<=b[2] || feet.minZ>=b[5]+1) continue;
                var pos = new BlockPos(Math.max(b[0],(int)Math.floor(feet.minX)),b[4],
                        Math.max(b[2],(int)Math.floor(feet.minZ)));
                if (mc.world.getBlockState(pos).isFullCube(mc.world,pos)) return id;
            }
            return -1;
        }
        if (Math.abs(feet.minY - (FLOOR+1)) > 1e-5) return -1;
        for (int x = (int)Math.floor(feet.minX); x <= Math.floor(feet.maxX); x++)
            for (int z = (int)Math.floor(feet.minZ); z <= Math.floor(feet.maxZ); z++) {
                if (Math.abs(x-origin) > width || z < -4 || z > target()+5) continue;
                var pos = new BlockPos(x,FLOOR,z);
                if (!mc.world.getBlockState(pos).isFullCube(mc.world,pos)) continue;
                if (z >= target()) return 1;
                if (z <= edge) return 0;
            }
        return -1;
    }
    JsonObject sample(MinecraftClient mc, int action, boolean spatial) {
        var p = mc.player;
        var s = new JsonObject();
        var v = p.getVelocity();
        s.add("pos", Bridge.JSON.toJsonTree(new double[]{p.getX(),p.getY(),p.getZ()}));
        s.add("vel", Bridge.JSON.toJsonTree(new double[]{v.x,v.y,v.z}));
        s.addProperty("yaw", p.getYaw());
        s.addProperty("pitch", p.getPitch());
        s.addProperty("ground", p.isOnGround());
        s.addProperty("sprint", p.isSprinting());
        s.addProperty("collision", p.horizontalCollision);
        s.addProperty("support", support(mc));
        s.addProperty("action", action);
        if (spatial) sensors(mc,s);
        return s;
    }
    private void sensors(MinecraftClient mc, JsonObject sample) {
        var p = mc.player;
        double angle = Math.toRadians(p.getYaw());
        Vec3d forward = new Vec3d(-Math.sin(angle),0,Math.cos(angle));
        Vec3d right = new Vec3d(-Math.cos(angle),0,-Math.sin(angle));
        var cells = new StringBuilder(105);
        for (int y=-1; y<=1; y++)
            for (int z=-1; z<=5; z++)
                for (int x=-2; x<=2; x++) {
                    Vec3d point = p.getPos().add(forward.multiply(z)).add(right.multiply(x)).add(0,y+.1,0);
                    var pos = BlockPos.ofFloored(point);
                    cells.append(mc.world.getBlockState(pos).getCollisionShape(mc.world,pos).isEmpty() ? '0' : '1');
                }
        sample.addProperty("grid", cells.toString());
        var rays = new JsonArray();
        for (int degrees : new int[]{-90,-45,0,45,90}) {
            double a = angle + Math.toRadians(degrees);
            Vec3d dir = new Vec3d(-Math.sin(a),0,Math.cos(a));
            Vec3d from = p.getPos().add(0,.5,0);
            rays.add(ray(mc,from,from.add(dir.multiply(6))));
            Vec3d ahead = from.add(dir.multiply(1.25));
            rays.add(ray(mc,ahead,ahead.add(0,-6,0)));
        }
        sample.add("rays",rays);
        var edges = new JsonArray();
        for (Vec3d dir : new Vec3d[]{forward,right,forward.negate(),right.negate()}) {
            double distance = 0;
            while (distance < 4) {
                Vec3d from = p.getPos().add(dir.multiply(distance)).add(0,.05,0);
                if (ray(mc,from,from.add(0,-.25,0)) >= .25) break;
                distance += .25;
            }
            edges.add(distance);
        }
        sample.add("edges",edges);
    }
    private static double ray(MinecraftClient mc, Vec3d from, Vec3d to) {
        var hit = mc.world.raycast(new RaycastContext(from,to,RaycastContext.ShapeType.COLLIDER,
                RaycastContext.FluidHandling.NONE,mc.player));
        return hit.getType() == HitResult.Type.MISS ? from.distanceTo(to) : from.distanceTo(hit.getPos());
    }
}
