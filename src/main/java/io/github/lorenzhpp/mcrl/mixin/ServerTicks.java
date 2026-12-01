package io.github.lorenzhpp.mcrl.mixin;

import io.github.lorenzhpp.mcrl.Mcrl;

import java.util.function.BooleanSupplier;
import net.minecraft.server.integrated.IntegratedServer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(IntegratedServer.class)
abstract class ServerTicks {
    @Inject(method = "tick", at = @At("HEAD"), cancellable = true)
    private void mcrlBefore(BooleanSupplier keepTicking, CallbackInfo ci) {
        if (!Mcrl.beforeServer((IntegratedServer) (Object) this)) ci.cancel();
    }

    @Inject(method = "tick", at = @At("RETURN"))
    private void mcrlAfter(BooleanSupplier keepTicking, CallbackInfo ci) {
        Mcrl.afterServer((IntegratedServer) (Object) this);
    }
}
