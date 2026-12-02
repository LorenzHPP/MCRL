package io.github.lorenzhpp.mcrl;

import java.util.*;
import net.minecraft.block.Block;
import net.minecraft.block.Blocks;
import net.minecraft.entity.vehicle.BoatEntity;
import net.minecraft.server.network.ServerPlayerEntity;
import net.minecraft.server.world.ServerWorld;
import net.minecraft.util.math.BlockPos;

/** Local coordinates (across, along) are shared by construction, gates and validity checks. */
record Course(String name, int originX, int originZ, int dx, int dz, int halfWidth, int length) {
    static Course named(String name) {
        return switch (name) {
            case "straight" -> new Course(name, 0, 0, 0, 1, 5, 48);
            case "validation" -> new Course(name, 20, -20, 1, 0, 4, 56);
            default -> throw new IllegalArgumentException("Unknown course: " + name);
        };
    }

    static final int FLOOR = 196;
    double along(double x, double z) { return (x - originX - .5) * dx + (z - originZ - .5) * dz; }
    double across(double x, double z) { return (x - originX - .5) * dz - (z - originZ - .5) * dx; }
    boolean valid(double x, double y, double z) {
        return Math.abs(across(x,z)) <= halfWidth + .5 && along(x,z) >= -3.5 && y >= FLOOR + .9;
    }
    void build(ServerWorld world) {
        for (int s = -4; s <= length + 5; s++) {
            for (int a = -halfWidth - 1; a <= halfWidth + 1; a++) {
                int x = originX + dx * s + dz * a;
                int z = originZ + dz * s - dx * a;
                world.setBlockState(new BlockPos(x,FLOOR,z), Blocks.BLUE_ICE.getDefaultState(), Block.NOTIFY_LISTENERS);
                if (Math.abs(a) > halfWidth) {
                    world.setBlockState(new BlockPos(x,FLOOR+1,z), Blocks.STONE.getDefaultState(), Block.NOTIFY_LISTENERS);
                }
            }
        }
    }

    UUID reset(ServerWorld world, ServerPlayerEntity player, long seed) {
        if (player.getVehicle() instanceof BoatEntity old && old.getCommandTags().contains("mcrl")) {
            player.stopRiding();
            old.discard();
        }
        // Clear an abandoned training boat after reconnecting or restarting the process.
        var bounds = new net.minecraft.util.math.Box(-12,FLOOR-5,-32,90,FLOOR+8,60);
        for (var old : world.getEntitiesByClass(BoatEntity.class, bounds, e -> e.getCommandTags().contains("mcrl"))) old.discard();
        var random = new Random(seed);
        double lateral = (random.nextDouble() - .5) * 1.5;
        double x = originX + .5 + dz * lateral;
        double z = originZ + .5 - dx * lateral;
        float yaw = (dx == 1 ? -90 : 0) + (float)((random.nextDouble() - .5) * 8);
        // The entity spawn packet encodes angles in 1/256 turns. Use that same
        // heading on both sides so a late orientation update cannot change tick zero.
        yaw = (float)(Math.floor(yaw * 256.0 / 360.0) * 360.0 / 256.0);
        player.teleport(world, x, FLOOR + 1, z, yaw, 0);
        player.setVelocity(net.minecraft.util.math.Vec3d.ZERO);
        player.velocityModified = true;
        var boat = new BoatEntity(world, x, FLOOR + 1, z);
        boat.setYaw(yaw);
        boat.addCommandTag("mcrl");
        if (!world.spawnEntity(boat) || !player.startRiding(boat, true)) throw new IllegalStateException("Could not mount boat");
        return boat.getUuid();
    }
}
