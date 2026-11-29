package com.g3g3ai.client;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.concurrent.ConcurrentHashMap;

/**
 * Servicio en primer plano («G3G3AI está respondiendo…») que vigila /api/activity mientras el PC
 * genera una respuesta y la app está en segundo plano o con la pantalla bloqueada: por cada
 * respuesta terminada o error nuevo lanza una notificación, y también cuando hay aprobaciones
 * pendientes. Se detiene cuando no queda nada en marcha (o a los 60 minutos).
 */
public class MonitorService extends Service {
    private static final String CH_STATE = "monitor";       // «está respondiendo…» (discreta)
    private static final String CH_ALERTS = "respuestas";   // avisos (los mismos que la web)
    private static final long POLL_MS = 10_000L;
    private static final long MAX_MS = 60 * 60_000L;        // tope: 60 minutos

    /** Avisos ya mostrados (sobrevive a reinicios del servicio dentro del proceso, para no repetir). */
    private static final ConcurrentHashMap.KeySetView<String, Boolean> seen = ConcurrentHashMap.newKeySet();

    private HandlerThread thread;
    private Handler handler;
    private String baseUrl;
    private String token;
    private String name;
    private int index;
    private long since;
    private long deadline;
    private int nextId = 1;
    private volatile boolean stopped;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || intent.getStringExtra("url") == null) {
            stopSelf();
            return START_NOT_STICKY;
        }
        baseUrl = intent.getStringExtra("url");
        token = intent.getStringExtra("token");
        name = intent.getStringExtra("name");
        index = intent.getIntExtra("index", -1);
        since = intent.getLongExtra("since", System.currentTimeMillis());
        deadline = System.currentTimeMillis() + MAX_MS;

        createChannels();
        goForeground();

        if (thread != null) thread.quitSafely();   // reiniciado mientras ya estaba: se sustituye el bucle
        thread = new HandlerThread("g3monitor");
        thread.start();
        handler = new Handler(thread.getLooper());
        handler.post(this::poll);
        return START_NOT_STICKY;
    }

    private void createChannels() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = getSystemService(NotificationManager.class);
        NotificationChannel estado = new NotificationChannel(CH_STATE, "G3G3AI en marcha", NotificationManager.IMPORTANCE_LOW);
        estado.setDescription("Aviso discreto mientras el PC genera una respuesta y la app está en segundo plano");
        nm.createNotificationChannel(estado);
        NotificationChannel avisos = new NotificationChannel(CH_ALERTS, "Respuestas de G3G3AI", NotificationManager.IMPORTANCE_DEFAULT);
        avisos.setDescription("Avisa cuando una respuesta termina o la IA necesita tu permiso");
        nm.createNotificationChannel(avisos);
    }

    private void goForeground() {
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, CH_STATE) : new Notification.Builder(this);
        b.setSmallIcon(R.drawable.ic_launcher)
                .setContentTitle("G3G3AI está respondiendo…")
                .setContentText("Te avisaremos cuando termine o necesite tu permiso.")
                .setOngoing(true)
                .setOnlyAlertOnce(true);
        Notification n = b.build();
        if (Build.VERSION.SDK_INT >= 31) {   // FOREGROUND_SERVICE_TYPE_DATA_SYNC existe desde Android 12
            startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(1, n);
        }
    }

    private void poll() {
        if (stopped) return;
        new Thread(() -> {
            JSONObject o = null;
            try {
                o = Net.http("GET", baseUrl + "/api/activity?since=" + since, null, 8000, token);
            } catch (Exception ignored) {
                // sin respuesta: se reintenta
            }
            JSONObject res = o;
            if (handler != null) handler.post(() -> process(res));
        }).start();
    }

    private void process(JSONObject o) {
        if (stopped) return;
        int status = o == null ? 0 : o.optInt("_status");
        if (status == 404) {
            stopSelf();   // servidor viejo sin /api/activity: nada que vigilar
            return;
        }
        if (status != 200) {
            schedule();   // caída puntual de red: se reintenta
            return;
        }
        since = o.optLong("now", since + POLL_MS);
        int running = o.optInt("running", 0);
        int pending = 0;
        JSONArray items = o.optJSONArray("items");
        if (items != null) {
            for (int i = 0; i < items.length(); i++) {
                JSONObject it = items.optJSONObject(i);
                if (it == null) continue;
                String type = it.optString("type");
                if ("approval".equals(type)) {
                    pending++;
                    String aid = it.optString("approval_id");
                    if (!aid.isEmpty() && seen.add("a|" + aid)) {
                        alert("Necesita tu permiso: " + it.optString("title"), it.optString("text"), it.optString("cid"));
                    }
                } else if ("done".equals(type) || "error".equals(type)) {
                    String key = type + "|" + it.optString("cid") + "|" + it.optLong("ts");
                    if (seen.add(key)) {
                        String title = it.optString("title");
                        alert("error".equals(type) ? "Error: " + title : title, it.optString("text"), it.optString("cid"));
                    }
                }
            }
        }
        if (seen.size() > 500) seen.clear();
        if ((running <= 0 && pending == 0) || System.currentTimeMillis() >= deadline) {
            stopSelf();
            return;
        }
        schedule();
    }

    private void schedule() {
        if (stopped || handler == null) return;
        handler.postDelayed(this::poll, POLL_MS);
    }

    /** Notificación con el aviso; al tocarla abre la conversación en la web. */
    private void alert(String title, String text, String cid) {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        Intent open = new Intent(this, WebActivity.class);
        open.putExtra("url", baseUrl);
        open.putExtra("token", token);
        open.putExtra("name", name);
        open.putExtra("index", index);
        open.putExtra("cid", cid);
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(this, (title + "|" + cid).hashCode(), open,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, CH_ALERTS) : new Notification.Builder(this);
        b.setSmallIcon(R.drawable.ic_launcher)
                .setContentTitle(clip(title, 80))
                .setContentText(clip(text, 200))
                .setStyle(new Notification.BigTextStyle().bigText(clip(text, 600)))
                .setAutoCancel(true)
                .setContentIntent(pi);
        ((NotificationManager) getSystemService(NOTIFICATION_SERVICE)).notify(nextId++, b.build());
    }

    private static String clip(String s, int n) {
        if (s == null) return "";
        return s.length() <= n ? s : s.substring(0, n - 1) + "…";
    }

    @Override
    public void onDestroy() {
        stopped = true;
        if (thread != null) thread.quitSafely();
        super.onDestroy();
    }
}
