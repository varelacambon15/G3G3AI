package com.g3g3ai.client;

import android.app.Activity;
import android.app.AlertDialog;
import android.widget.Toast;

/**
 * Enciende un equipo por Wake-on-LAN: envía el paquete mágico y sondea sus direcciones cada pocos
 * segundos hasta 2 minutos; cuando responde, avisa para abrirlo. Si no hay MAC guardada, explica
 * cómo conseguirla (conectar una vez con el PC encendido).
 */
final class Wake {
    interface Listener { void onUp(); }

    private static final long MAX_WAIT_MS = 2 * 60_000L;   // hasta 2 minutos

    private Wake() {}

    /** Flujo completo: aviso si faltan MACs, paquete mágico, sondeo y apertura. */
    static void start(Activity a, Servers.Server s, Listener cb) {
        if (s == null) return;
        String nombre = s.name.isEmpty() ? s.urls.get(0) : s.name;
        if (s.macs.isEmpty()) {
            new AlertDialog.Builder(a)
                    .setTitle("Encender " + nombre)
                    .setMessage("Todavía no sé qué tarjeta de red tiene este equipo: conéctate una vez con el PC "
                            + "encendido y la app guardará su dirección MAC sola.\n\nRecuerda: el Wake-on-LAN hay que "
                            + "activarlo en la BIOS/UEFI y en el adaptador de red del PC, y sólo funciona con el móvil "
                            + "en la misma red.")
                    .setPositiveButton("Entendido", null)
                    .show();
            return;
        }
        final boolean[] cancelled = {false};
        AlertDialog waiting = new AlertDialog.Builder(a)
                .setTitle("Encendiendo " + nombre)
                .setMessage("Enviando el paquete de encendido y esperando a que responda (hasta 2 minutos)…")
                .setNegativeButton("Cancelar", (d, w) -> cancelled[0] = true)
                .show();
        new Thread(() -> {
            long deadline = System.currentTimeMillis() + MAX_WAIT_MS;
            boolean up = false;
            while (System.currentTimeMillis() < deadline && !cancelled[0]) {
                Net.wakeOnLan(s.macs);   // se reenvía en cada ronda, por si se perdió el paquete
                if (Net.probe(s.urls, s.token) != null) { up = true; break; }
                try {
                    Thread.sleep(1500);   // el sondeo ya tarda unos segundos; pausa breve entre rondas
                } catch (InterruptedException e) {
                    return;
                }
            }
            final boolean ok = up && !cancelled[0];
            final boolean timedOut = !up && !cancelled[0];
            a.runOnUiThread(() -> {
                if (a.isFinishing()) return;
                if (waiting.isShowing()) waiting.dismiss();
                if (cancelled[0]) return;
                if (ok) {
                    Toast.makeText(a, "¡" + nombre + " está encendido!", Toast.LENGTH_SHORT).show();
                    cb.onUp();
                } else if (timedOut) {
                    new AlertDialog.Builder(a)
                            .setTitle(nombre + " no respondió")
                            .setMessage("Pasaron 2 minutos y el equipo no se ha encendido. Comprueba que el "
                                    + "Wake-on-LAN está activado en la BIOS/UEFI y en el adaptador de red del PC, "
                                    + "y que el móvil está en la misma red.")
                            .setPositiveButton("OK", null)
                            .show();
                }
            });
        }).start();
    }
}
