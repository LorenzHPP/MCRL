package io.github.lorenzhpp.mcrl;

import com.google.gson.JsonObject;
import java.util.ArrayList;
import java.util.Random;
import net.minecraft.block.Block;
import net.minecraft.block.Blocks;
import net.minecraft.server.world.ServerWorld;
import net.minecraft.util.math.BlockPos;

/** Generated full-block courses. Platform IDs are the array indices, with start at zero. */
record Route(int stage, int[][] platforms, int[][] routes, double[] start, int[] obstacle) {
    static Route generate(int stage,long seed) {
        if (stage<1 || stage>9) throw new IllegalArgumentException("Stage must be 1..9");
        var rng = new Random(seed);
        var boxes = new ArrayList<int[]>();
        int x = 120 + stage*24, y = Parkour.FLOOR, z = 0;
        boxes.add(new int[]{x-3,y,-5,x+3,y,z});
        int jumps = stage>=9 ? 3+rng.nextInt(3) : stage>=7 ? 3 : 1;
        int[] obstacle = {};
        int[][] links = new int[jumps+1][];
        for (int i=1;i<=jumps;i++) {
            int gap = stage==1 ? 0 : stage==2 ? 1 : 1+rng.nextInt(2);
            if (stage>=8 && i==2) gap=3;
            int halfWidth = stage<=3 ? 3 : stage>=8 && i==2 ? 0 : 1;
            if (stage>=5 && gap!=3) y += rng.nextBoolean() ? 1 : -1;
            if (stage>=6) x += rng.nextBoolean() ? 1 : -1;
            int near = z+gap+1;
            z = near+(stage>=7 ? 3 : 2);
            boxes.add(new int[]{x-halfWidth,y,near,x+halfWidth,y,z});
            links[i-1] = new int[]{i};
        }
        links[jumps] = new int[]{};
        if (stage>=8) {
            int[] landing = boxes.get(1);
            obstacle = new int[]{landing[0],landing[1]+1,landing[2]+2,landing[0],landing[1]+2,landing[2]+2};
        }
        if (stage==9 && rng.nextBoolean()) {
            int[] firstLanding=boxes.get(1);
            int[] alternative=firstLanding.clone();
            firstLanding[3]=firstLanding[0];
            alternative[0]=alternative[3];
            boxes.add(2,alternative);
            links=new int[boxes.size()][];
            links[0]=new int[]{1,2};
            links[1]=links[2]=new int[]{3};
            for (int i=3;i<links.length-1;i++) links[i]=new int[]{i+1};
            links[links.length-1]=new int[]{};
            obstacle=new int[]{};
        }
        int[] first = boxes.get(0);
        double startZ = stage==1 ? -.75 : stage==2 ? .2 : -1.5-rng.nextDouble()*2;
        return new Route(stage,boxes.toArray(int[][]::new),links,
                new double[]{(first[0]+first[3]+1)*.5+(rng.nextDouble()-.5)*.8,first[1]+1,startZ},obstacle);
    }

    static Route jumpChain(long seed,int variant) {
        var rng = new Random(seed);
        int center = 384;
        int floor = Parkour.FLOOR;
        int[][] boxes = new int[4][];
        boxes[0] = new int[]{center-3,floor,-5,center+3,floor,0};
        int[] gaps = {1,variant==2 ? 2 : 1,2};
        for (int i=1;i<boxes.length;i++) {
            int near = boxes[i-1][5]+gaps[i-1]+1;
            int offset = i==3 && variant>0 ? 1 : 0;
            int width = i==3 ? 2 : 3;
            boxes[i] = new int[]{center+offset-width,floor,near,center+offset+width,floor,near+3};
        }
        double x = center+.5+(rng.nextDouble()-.5)*.8;
        double z = .15+rng.nextDouble()*.25;
        return new Route(7,boxes,new int[][]{{1},{2},{3},{}},new double[]{x,floor+1,z},new int[]{});
    }

    JsonObject geometry(String name) {
        var g = Bridge.JSON.toJsonTree(this).getAsJsonObject();
        g.addProperty("name",name);
        g.addProperty("geometry_version",2);
        g.addProperty("world_seed",47181);
        g.addProperty("movement",stage==1);
        int low = platforms[0][1];
        for (int[] box : platforms) low = Math.min(low,box[1]);
        g.addProperty("floor",low);
        return g;
    }

    void build(ServerWorld world) {
        int center = (platforms[0][0]+platforms[0][3])/2;
        // This reserved volume is bounded and belongs exclusively to this stage.
        // Clear it after a process restart as well as when changing a layout seed.
        var pos = new BlockPos.Mutable();
        for (int x=center-10;x<=center+10;x++)
            for (int y=Parkour.FLOOR-6;y<=Parkour.FLOOR+7;y++)
                for (int z=-5;z<=45;z++) {
                    pos.set(x,y,z);
                    if (!world.getBlockState(pos).isAir())
                        world.setBlockState(pos,Blocks.AIR.getDefaultState(),Block.NOTIFY_LISTENERS);
                }
        for (int[] p : platforms) fill(world,p,Blocks.SMOOTH_STONE);
        if (obstacle.length!=0) fill(world,obstacle,Blocks.STONE);
    }

    static void fill(ServerWorld world,int[] p,Block block) {
        var pos = new BlockPos.Mutable();
        for (int x=p[0];x<=p[3];x++)
            for (int y=p[1];y<=p[4];y++)
                for (int z=p[2];z<=p[5];z++)
                    world.setBlockState(pos.set(x,y,z),block.getDefaultState(),Block.NOTIFY_LISTENERS);
    }
}
