package com.g3g3ai.client;

import android.annotation.TargetApi;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ShortcutInfo;
import android.content.pm.ShortcutManager;
import android.graphics.drawable.Icon;
import android.os.Build;

import java.util.ArrayList;
import java.util.List;

/**
 * Accesos directos al mantener pulsado el icono de la app (dinámicos, se ajustan a tus equipos):
 * «Nuevo chat» en el último equipo, «Encender PC» el último equipo y «Chat directo».
 */
final class Shortcuts {
    private Shortcuts() {}

    static void update(Context c) {
        if (Build.VERSION.SDK_INT < 25) return;
        ShortcutManager sm = c.getSystemService(ShortcutManager.class);
        if (sm == null) return;
        List<Servers.Server> servers = Servers.load(c);
        int last = Servers.lastIndex(c);
        List<ShortcutInfo> out = new ArrayList<>();
        if (last >= 0 && last < servers.size()) {
            Servers.Server s = servers.get(last);
            String label = s.name.isEmpty() ? s.url : s.name;
            Intent chat = new Intent(c, WebActivity.class)
                    .setAction("com.g3g3ai.SHORTCUT_CHAT")
                    .putStringArrayListExtra("urls", new ArrayList<>(s.urls))
                    .putExtra("url", s.url)
                    .putExtra("token", s.token)
                    .putExtra("name", s.name)
                    .putExtra("index", last)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            out.add(info(c, "nuevo", "Nuevo chat", "Nuevo chat en " + label, chat));
            Intent wake = new Intent(c, ServersActivity.class)
                    .setAction("com.g3g3ai.SHORTCUT_WAKE")
                    .putExtra("wol", true)
                    .putExtra("noauto", true)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            out.add(info(c, "encender", "Encender PC", "Encender " + label, wake));
        }
        Intent direct = new Intent(c, WebActivity.class)
                .setAction("com.g3g3ai.SHORTCUT_DIRECT")
                .putExtra("direct", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        out.add(info(c, "directo", "Chat directo", "Chat directo con API", direct));
        try {
            sm.setDynamicShortcuts(out);
        } catch (Exception ignored) {
            // el lanzador no admite accesos directos: no pasa nada
        }
    }

    @TargetApi(25)   // update() ya comprueba la versión antes de llamar
    private static ShortcutInfo info(Context c, String id, String shortLabel, String longLabel, Intent intent) {
        try {
            return new ShortcutInfo.Builder(c, id)
                    .setShortLabel(shortLabel)
                    .setLongLabel(longLabel)
                    .setIcon(Icon.createWithResource(c, R.drawable.ic_launcher))
                    .setIntent(intent)
                    .build();
        } catch (Exception e) {
            throw new IllegalStateException("No se pudo crear el acceso directo " + id, e);
        }
    }
}
