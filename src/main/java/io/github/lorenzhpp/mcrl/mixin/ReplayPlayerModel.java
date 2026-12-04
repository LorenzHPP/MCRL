package io.github.lorenzhpp.mcrl.mixin;

import io.github.lorenzhpp.mcrl.ReplayLook.Ghost;
import net.minecraft.client.render.entity.model.PlayerEntityModel;
import net.minecraft.entity.LivingEntity;
import net.minecraft.util.math.MathHelper;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.ModifyArgs;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;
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

    @Inject(method = "setAngles(Lnet/minecraft/entity/LivingEntity;FFFFF)V", at = @At("TAIL"))
    private void mcrl$airbornePose(LivingEntity entity, float limbAngle, float limbDistance, float age,
                                   float headYaw, float headPitch, CallbackInfo ci) {
        if (!(entity instanceof Ghost ghost) || ghost.replayMotion() == null) return;
        var motion = ghost.replayMotion();
        float weight = motion.airborne();
        if (weight <= 0f) return;

        var model = (PlayerEntityModel<?>)(Object)this;
        float lift = motion.lift();
        model.leftArm.pitch = MathHelper.lerp(weight, model.leftArm.pitch, -.38f - .35f * lift);
        model.rightArm.pitch = MathHelper.lerp(weight, model.rightArm.pitch, -.65f - .35f * lift);
        model.leftArm.roll = MathHelper.lerp(weight, model.leftArm.roll, -.26f + .12f * lift);
        model.rightArm.roll = MathHelper.lerp(weight, model.rightArm.roll, .26f - .12f * lift);
        model.leftLeg.pitch = MathHelper.lerp(weight, model.leftLeg.pitch, -.50f - .36f * lift);
        model.rightLeg.pitch = MathHelper.lerp(weight, model.rightLeg.pitch, .27f + .24f * lift);
        model.leftSleeve.copyTransform(model.leftArm);
        model.rightSleeve.copyTransform(model.rightArm);
        model.leftPants.copyTransform(model.leftLeg);
        model.rightPants.copyTransform(model.rightLeg);
    }
}
