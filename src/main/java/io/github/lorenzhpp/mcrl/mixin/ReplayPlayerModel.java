package io.github.lorenzhpp.mcrl.mixin;

import io.github.lorenzhpp.mcrl.ReplayLook.Ghost;
import net.minecraft.client.render.entity.model.PlayerEntityModel;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.ModifyArgs;
import org.spongepowered.asm.mixin.injection.invoke.arg.Args;

@Mixin(PlayerEntityModel.class)
abstract class ReplayPlayerModel {
    @ModifyArgs(method = "setAngles(Lnet/minecraft/entity/LivingEntity;FFFFF)V", at = @At(value = "INVOKE",
            target = "Lnet/minecraft/client/render/entity/model/BipedEntityModel;setAngles(Lnet/minecraft/entity/LivingEntity;FFFFF)V"))
    private void mcrl$replayGait(Args args) {
        if (!(args.get(0) instanceof Ghost ghost) || ghost.replayMotion() == null) return;
        var motion = ghost.replayMotion();
        args.set(1, motion.phase());
        args.set(2, motion.stride());
        args.set(3, motion.tick());
    }
}
