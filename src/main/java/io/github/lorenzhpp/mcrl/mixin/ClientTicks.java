package io.github.lorenzhpp.mcrl.mixin;

import io.github.lorenzhpp.mcrl.Mcrl;

import net.minecraft.client.MinecraftClient;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(MinecraftClient.class)
abstract class ClientTicks {
    @Inject(method = "render", at = @At("HEAD"))
    private void mcrlPump(boolean tick, CallbackInfo ci) {
        Mcrl.pump((MinecraftClient) (Object) this);
    }
    @Inject(method = "render", at = @At("RETURN"))
    private void mcrlRendered(boolean tick, CallbackInfo ci) {
        Mcrl.afterRender((MinecraftClient) (Object) this);
    }

    @Inject(method = "tick", at = @At("HEAD"), cancellable = true)
    private void mcrlBefore(CallbackInfo ci) {
        if (!Mcrl.beforeClient((MinecraftClient) (Object) this)) ci.cancel();
    }

    @Inject(method = "tick", at = @At("RETURN"))
    private void mcrlAfter(CallbackInfo ci) {
        Mcrl.afterClient((MinecraftClient) (Object) this);
    }
}
