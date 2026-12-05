package com.g3g3ai.client;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.util.Base64;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

/**
 * «Compartir con G3G3AI» desde cualquier app: texto, enlaces, fotos y documentos. Lee lo compartido,
 * lo guarda en preferencias (con copia en caché, caduca en una hora) y abre el último equipo usado
 * (o el chat directo si no hay equipos); la página lo coloca en el cuadro de texto sin enviarlo.
 */
public class ShareActivity extends Activity {
    static final long MAX_FILE = 25L * 1024 * 1024;   // por archivo
    private static final String PREFS = "g3g3ai";
    private static final String KEY_JSON = "share_json";
    private static final String KEY_TIME = "share_time";
    private static final String KEY_FILES = "share_files";
    private static final long MAX_AGE_MS = 60 * 60 * 1000L;   // una hora

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Intent in = getIntent();
        new Thread(() -> {
            String json;
            int skipped = 0;
            try {
                JSONObject out = new JSONObject();
                String text = in.getStringExtra(Intent.EXTRA_TEXT);
                String subject = in.getStringExtra(Intent.EXTRA_SUBJECT);
                StringBuilder t = new StringBuilder();
                if (subject != null && !subject.isEmpty() && (text == null || !text.contains(subject))) t.append(subject).append("\n\n");
                if (text != null) t.append(text);
                out.put("text", t.toString().trim());
                List<Uri> uris = new ArrayList<>();
                if (Intent.ACTION_SEND_MULTIPLE.equals(in.getAction())) {
                    ArrayList<Uri> list = in.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                    if (list != null) uris.addAll(list);
                } else {
                    Uri u = in.getParcelableExtra(Intent.EXTRA_STREAM);
                    if (u != null) uris.add(u);
                }
                JSONArray files = new JSONArray();
                for (int i = 0; i < uris.size(); i++) {
                    Uri u = uris.get(i);
                    byte[] data = read(u);
                    if (data == null) { skipped++; continue; }
                    String mime = getContentResolver().getType(u);
                    JSONObject file = new JSONObject()
                            .put("name", nameOf(u))
                            .put("mime", mime == null ? "application/octet-stream" : mime)
                            .put("data", Base64.encodeToString(data, Base64.NO_WRAP));
                    File copy = copyToCache(data, i);   // copia por si el original caduca; se borra al entregar
                    if (copy != null) file.put("path", copy.getAbsolutePath());
                    files.put(file);
                }
                out.put("files", files);
                json = out.toString();
            } catch (Exception e) {
                json = null;
            }
            final String result = json;
            final int skippedFinal = skipped;
            runOnUiThread(() -> deliver(result, skippedFinal));
        }).start();
    }

    /**
     * Guarda el JSON pendiente con su marca de tiempo y la lista de copias en caché que referencia.
     * Así sobrevive a que Android mate el proceso mientras se abría la app.
     */
    static void savePending(Context c, String json) {
        if (json == null) return;
        List<String> paths = new ArrayList<>();
        try {
            JSONArray files = new JSONObject(json).optJSONArray("files");
            if (files != null) {
                for (int i = 0; i < files.length(); i++) {
                    JSONObject f = files.optJSONObject(i);
                    if (f == null) continue;
                    String p = f.optString("path");
                    if (!p.isEmpty()) paths.add(p);
                }
            }
        } catch (Exception ignored) {
            // JSON raro: no hay copias que limpiar
        }
        c.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString(KEY_JSON, json)
                .putLong(KEY_TIME, System.currentTimeMillis())
                .putString(KEY_FILES, new JSONArray(paths).toString())
                .apply();
    }

    /**
     * Devuelve el JSON pendiente sólo si tiene menos de una hora y lo borra (entrega única).
     * Si caducó, borra también los archivos copiados en caché que referencia.
     */
    static String loadPending(Context c) {
        SharedPreferences prefs = c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String json = prefs.getString(KEY_JSON, "");
        if (json.isEmpty()) return null;
        long time = prefs.getLong(KEY_TIME, 0);
        JSONArray paths = new JSONArray();
        try {
            paths = new JSONArray(prefs.getString(KEY_FILES, "[]"));
        } catch (Exception ignored) {
            // sin lista de copias
        }
        prefs.edit().remove(KEY_JSON).remove(KEY_TIME).remove(KEY_FILES).apply();
        boolean expired = time <= 0 || System.currentTimeMillis() - time > MAX_AGE_MS;
        deleteCached(paths);   // el JSON lleva los datos en base64: las copias ya no hacen falta
        return expired ? null : json;
    }

    private static void deleteCached(JSONArray paths) {
        for (int i = 0; i < paths.length(); i++) {
            String p = paths.optString(i);
            if (p.isEmpty()) continue;
            try {
                File f = new File(p);
                if (f.exists() && !f.delete()) f.deleteOnExit();
            } catch (Exception ignored) {
                // fichero ya borrado o sin permiso: no es grave
            }
        }
    }

    private File copyToCache(byte[] data, int i) {
        try {
            File f = new File(getCacheDir(), "g3share_" + System.currentTimeMillis() + "_" + i);
            try (FileOutputStream out = new FileOutputStream(f)) {
                out.write(data);
            }
            return f;
        } catch (Exception ignored) {
            return null;   // sin espacio: se comparte igual con los datos en base64
        }
    }

    private void deliver(String json, int skipped) {
        if (json == null) {
            Toast.makeText(this, "No se pudo leer lo compartido", Toast.LENGTH_LONG).show();
            finish();
            return;
        }
        if (skipped > 0) Toast.makeText(this, skipped + " archivo(s) omitidos: superan 25 MB o no se pudieron leer", Toast.LENGTH_LONG).show();
        savePending(this, json);
        Intent web = new Intent(this, WebActivity.class);
        List<Servers.Server> servers = Servers.load(this);
        int last = Servers.lastIndex(this);
        if (last >= 0 && last < servers.size()) {
            Servers.Server s = servers.get(last);
            web.putExtra("url", s.url);
            web.putExtra("urls", new ArrayList<>(s.urls));
            web.putExtra("token", s.token);
            web.putExtra("name", s.name);
            web.putExtra("index", last);
        } else {
            web.putExtra("direct", true);
        }
        web.putExtra("share", true);
        web.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        startActivity(web);
        finish();
    }

    private byte[] read(Uri u) {
        try (InputStream is = getContentResolver().openInputStream(u)) {
            if (is == null) return null;
            ByteArrayOutputStream bo = new ByteArrayOutputStream();
            byte[] buf = new byte[64 * 1024];
            int n;
            long total = 0;
            while ((n = is.read(buf)) > 0) {
                total += n;
                if (total > MAX_FILE) return null;
                bo.write(buf, 0, n);
            }
            return bo.toByteArray();
        } catch (Exception e) {
            return null;
        }
    }

    private String nameOf(Uri u) {
        try (Cursor c = getContentResolver().query(u, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                String n = c.getString(0);
                if (n != null && !n.isEmpty()) return n;
            }
        } catch (Exception ignored) {
            // sin nombre: se usa el final de la ruta
        }
        String p = u.getLastPathSegment();
        return p == null ? "archivo" : p;
    }
}
