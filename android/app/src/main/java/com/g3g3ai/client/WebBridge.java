package com.g3g3ai.client;

import android.webkit.JavascriptInterface;

/**
 * Puente seguro para la interfaz servida por el PC. Sólo expone lo que la web necesita de la app
 * (señal de ocupado para los avisos, micrófono para la voz y olvido de la contraseña al cerrar
 * sesión); a diferencia de {@link NativeBridge} (sólo para la página empaquetada), nunca ve las
 * claves API del chat directo.
 */
final class WebBridge {
    private final WebActivity activity;

    WebBridge(WebActivity activity) {
        this.activity = activity;
    }

    /** La web avisa que empezó o terminó una respuesta (para los avisos en segundo plano). */
    @JavascriptInterface
    public void setBusy(boolean busy) {
        activity.runOnUiThread(() -> activity.onBusyChanged(busy));
    }

    /** La web pide grabar voz: la app graba con su micrófono. */
    @JavascriptInterface
    public void recordStart() {
        activity.runOnUiThread(activity::startVoice);
    }

    /** La web termina la grabación: la app devuelve el WAV por g3VoiceResult. */
    @JavascriptInterface
    public void recordStop() {
        activity.runOnUiThread(activity::stopVoice);
    }

    /** La web ha cerrado sesión: la app borra la contraseña guardada de este equipo. */
    @JavascriptInterface
    public void forgetToken() {
        activity.runOnUiThread(activity::forgetToken);
    }
}
