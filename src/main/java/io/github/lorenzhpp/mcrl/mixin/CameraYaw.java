package io.github.lorenzhpp.mcrl.mixin;

import io.github.lorenzhpp.mcrl.Mcrl;
import net.minecraft.client.render.Camera;
import net.minecraft.entity.Entity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.Shadow;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.ModifyArg;

@Mixin(Camera.class)
abstract class CameraYaw {
    @Shadow
    private Entity focusedEntity;

    @ModifyArg(method = "update", at = @At(value = "INVOKE",
            target = "Lnet/minecraft/client/render/Camera;setRotation(FF)V", ordinal = 0), index = 0)
    private float mcrlInterpolateYaw(float yaw) {
        return Mcrl.cameraYaw(focusedEntity, yaw);
    }
}
