package com.g3g3ai.client;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.provider.MediaStore;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.ArrayList;
import java.util.List;

/**
 * Muestra la interfaz web de G3G3AI con soporte de cámara, archivos, descargas, voz y reconexión
 * automática (prueba las direcciones del equipo en orden: LAN y Tailscale).
 */
public class WebActivity extends Activity {
    private static final int REQ_FILES = 1;
    private static final int REQ_MIC = 2;
    private static final int REQ_NOTIF = 3;
    private static final long MAX_VOICE_MS = 5 * 60_000L;   // tope de grabación: 5 minutos

    private WebView web;
    private View errorView;          // pantalla de error del chat directo
    private TextView errorText;
    private View reconnectView;      // «Reconectando…» cuando el equipo no responde
    private TextView reconnectText;
    private String baseUrl;          // base actual (va cambiando al reconectar)
    private List<String> urls;       // todas las direcciones del equipo
    private String token;
    private String name;
    private String cid;              // conversación que hay que abrir (avisos)
    private int serverIndex = -1;
    private int urlPos = 0;
    private ValueCallback<Uri[]> fileCallback;
    private Uri cameraUri;
    private boolean direct;
    private boolean forceReload;    // al cambiar de modo, no restaurar la página anterior
    private NativeBridge bridge;
    private boolean resumed;
    private boolean busy;
    private int attempts;            // reintentos de reconexión
    private boolean netFetched;      // ya actualizamos las direcciones con /api/status
    private final Handler ui = new Handler();
    private Runnable reconnectRun;

    // Voz nativa
    private volatile Thread micThread;
    private AudioRecord mic;
    private ByteArrayOutputStream pcm;
    private long micStart;
    private boolean pendingVoice;   // esperando a que se conceda RECORD_AUDIO

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        forceReload = getIntent().getBooleanExtra("force", false);
        if (forceReload) getIntent().removeExtra("force");
        direct = getIntent().getBooleanExtra("direct", false);
        token = getIntent().getStringExtra("token");
        name = getIntent().getStringExtra("name");
        cid = getIntent().getStringExtra("cid");
        serverIndex = getIntent().getIntExtra("index", -1);
        List<String> extras = getIntent().getStringArrayListExtra("urls");
        urls = extras != null && !extras.isEmpty() ? new ArrayList<>(extras) : new ArrayList<>();
        String single = getIntent().getStringExtra("url");
        if (single != null && !single.isEmpty() && !urls.contains(single)) urls.add(0, single);
        if (urls.isEmpty()) urls.add(direct ? "file:///android_asset/direct" : "");
        urlPos = getIntent().getIntExtra("urlpos", 0);
        if (urlPos < 0 || urlPos >= urls.size()) urlPos = 0;
        baseUrl = direct ? "file:///android_asset/direct" : urls.get(urlPos);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        errorView = buildErrorView();
        errorView.setVisibility(View.GONE);
        root.addView(errorView, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        reconnectView = buildReconnectView();
        reconnectView.setVisibility(View.GONE);
        root.addView(reconnectView, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);

        WebSettings ws = web.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setDatabaseEnabled(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        // El chat directo es una página empaquetada en la APK (file:///android_asset)
        ws.setAllowFileAccess(direct);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        ws.setUserAgentString(ws.getUserAgentString() + " G3G3AI-Android/0.5");
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                Uri base = Uri.parse(baseUrl);
                boolean sameServer = direct ? "file".equals(u.getScheme())
                        : u.getHost() != null && u.getHost().equals(base.getHost()) && u.getPort() == base.getPort();
                if (sameServer || "blob".equals(u.getScheme()) || "data".equals(u.getScheme())) return false;
                // Enlaces externos (fuentes de la búsqueda web, etc.) en el navegador
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (ActivityNotFoundException ignored) {
                    // sin navegador: no hacemos nada
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (!req.isForMainFrame()) return;
                if (direct) {
                    errorText.setText("No se puede abrir el chat directo\n\n" + err.getDescription());
                    errorView.setVisibility(View.VISIBLE);
                } else {
                    reconnect();   // el equipo no responde: «Reconectando…» en vez de una página de error
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();
                if (!"about:blank".equals(url)) {
                    if (reconnectView.getVisibility() == View.VISIBLE) reconnectView.setVisibility(View.GONE);
                    attempts = 0;
                    maybeFetchNet();
                }
                deliverShare();
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                openChooser(params);
                return true;
            }

            /** Micrófono/cámara por getUserMedia (cuando la web va por HTTPS): se cede si el usuario ya lo dio. */
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> {
                    List<String> ok = new ArrayList<>();
                    for (String r : request.getResources()) {
                        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r) && hasPermission(Manifest.permission.RECORD_AUDIO)) {
                            ok.add(r);
                        }
                    }
                    if (ok.isEmpty()) request.deny();
                    else request.grant(ok.toArray(new String[0]));
                });
            }
        });

        web.setDownloadListener((url, userAgent, contentDisposition, mimeType, length) -> download(url, userAgent, contentDisposition, mimeType));

        // Avisos del sistema (sólo muestra notificaciones: seguro también para la interfaz del PC)
        web.addJavascriptInterface(new Notifier(this), "G3Notify");

        if (direct) {
            // El puente con las claves API sólo existe para la página local, nunca para un servidor
            bridge = new NativeBridge(this, web);
            web.addJavascriptInterface(bridge, "G3Native");
        } else {
            // Para la interfaz del PC: sólo lo seguro (avisos, voz y olvido de la contraseña)
            web.addJavascriptInterface(new WebBridge(this), "G3Native");
            askNotificationsOnce();
        }

        if (direct) {
            web.loadUrl("file:///android_asset/direct/index.html");
        } else if (savedInstanceState != null && !forceReload) {
            web.restoreState(savedInstanceState);
        } else {
            forceReload = false;
            web.loadUrl(firstPage());
        }
    }

    /**
     * Accesos directos y avisos: la actividad es singleTop, así que un nuevo intent puede llegar
     * mientras ya estaba abierta. Cambia de equipo (o de modo) y abre la conversación pedida.
     */
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (isFinishing()) return;
        boolean newDirect = intent.getBooleanExtra("direct", false);
        if (newDirect != direct) {
            // recreate() crea otra instancia: el aviso viaja en el intent, no en un campo
            intent.putExtra("force", true);
            setIntent(intent);
            recreate();   // el puente G3Native es distinto en el chat directo y en la web del PC
            return;
        }
        token = intent.getStringExtra("token");
        name = intent.getStringExtra("name");
        cid = intent.getStringExtra("cid");
        int idx = intent.getIntExtra("index", -1);
        if (idx >= 0) serverIndex = idx;
        List<String> extras = intent.getStringArrayListExtra("urls");
        urls = extras != null && !extras.isEmpty() ? new ArrayList<>(extras) : new ArrayList<>();
        String single = intent.getStringExtra("url");
        if (single != null && !single.isEmpty() && !urls.contains(single)) urls.add(0, single);
        if (urls.isEmpty()) urls.add(newDirect ? "file:///android_asset/direct" : "");
        urlPos = intent.getIntExtra("urlpos", 0);
        if (urlPos < 0 || urlPos >= urls.size()) urlPos = 0;
        baseUrl = newDirect ? "file:///android_asset/direct" : urls.get(urlPos);
        attempts = 0;
        netFetched = false;
        if (reconnectRun != null) ui.removeCallbacks(reconnectRun);
        reconnectView.setVisibility(View.GONE);
        if (newDirect) web.loadUrl("file:///android_asset/direct/index.html");
        else web.loadUrl(firstPage());
    }

    /** La primera página: la conversación del aviso (?c=) y la contraseña en la URL, como hace la web. */
    private String firstPage() {
        String first = urls.get(urlPos) + "/";
        boolean hasCid = cid != null && !cid.isEmpty();
        String q = hasCid ? "?c=" + Uri.encode(cid) : "?";
        if (token != null && !token.isEmpty()) q += (hasCid ? "&" : "") + "token=" + Uri.encode(token);
        return first + q;
    }

    // --- Reconexión automática (prueba las direcciones en orden, con espera creciente) --------------
    private void reconnect() {
        if (!resumed) return;   // en segundo plano no reintenta; al volver, onResume lo relanza
        reconnectView.setVisibility(View.VISIBLE);
        long delay = Math.min(15000, 1000L << Math.min(attempts, 4));   // 1, 2, 4, 8, 15 s
        attempts++;
        reconnectText.setText("Reconectando… (intento " + attempts + ")");
        if (reconnectRun != null) ui.removeCallbacks(reconnectRun);
        reconnectRun = () -> {
            if (!resumed || isFinishing()) return;
            urlPos = (urlPos + 1) % urls.size();
            baseUrl = urls.get(urlPos);
            web.loadUrl(firstPage());
        };
        ui.postDelayed(reconnectRun, delay);
    }

    /** Al conectar, guarda las direcciones y MACs que trae /api/status (net.lan, net.tailscale, net.macs). */
    private void maybeFetchNet() {
        if (direct || serverIndex < 0 || netFetched) return;
        netFetched = true;
        new Thread(() -> {
            try {
                JSONObject o = Net.http("GET", urls.get(urlPos) + "/api/status", null, 4000, token);
                JSONObject net = o.optInt("_status") == 200 ? o.optJSONObject("net") : null;
                if (net == null) return;   // servidor viejo: se degrada sin errores
                Servers.updateNetwork(this, serverIndex, net);
                List<Servers.Server> list = Servers.load(this);
                if (serverIndex >= list.size()) return;
                List<String> fresh = new ArrayList<>(list.get(serverIndex).urls);
                runOnUiThread(() -> {
                    if (isFinishing()) return;
                    urls = fresh;
                    int p = fresh.indexOf(baseUrl);
                    urlPos = p >= 0 ? p : 0;
                });
            } catch (Exception ignored) {
                // sin respuesta: no pasa nada
            }
        }).start();
    }

    // --- Avisos en segundo plano: el servicio sólo está en marcha cuando el PC «está ocupado» ---------
    void onBusyChanged(boolean busy) {
        this.busy = busy;
        if (busy && !resumed) startMonitor();   // la web empezó una respuesta con la app en segundo plano
    }

    private void startMonitor() {
        if (direct || isFinishing() || baseUrl == null) return;
        Intent i = new Intent(this, MonitorService.class);
        i.putExtra("url", baseUrl);
        i.putExtra("token", token);
        i.putExtra("name", name);
        i.putExtra("index", serverIndex);
        i.putExtra("since", System.currentTimeMillis());
        try {
            if (Build.VERSION.SDK_INT >= 26) startForegroundService(i);
            else startService(i);
        } catch (Exception ignored) {
            // sin permiso para servicios en segundo plano: nos quedamos sin avisos, sin errores
        }
    }

    private void stopMonitor() {
        stopService(new Intent(this, MonitorService.class));
    }

    /** Pide el permiso de notificaciones (Android 13+) una sola vez, la primera conexión. */
    private void askNotificationsOnce() {
        if (Build.VERSION.SDK_INT < 33) return;
        if (hasPermission(Manifest.permission.POST_NOTIFICATIONS)) return;
        if (getSharedPreferences("g3g3ai", MODE_PRIVATE).getBoolean("notifAsked", false)) return;
        getSharedPreferences("g3g3ai", MODE_PRIVATE).edit().putBoolean("notifAsked", true).apply();
        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF);
    }

    /** La web ha cerrado sesión: se borra la contraseña guardada de este equipo. */
    void forgetToken() {
        token = "";
        if (serverIndex >= 0) Servers.clearToken(this, serverIndex);
        Toast.makeText(this, "Sesión cerrada: se borró la contraseña de este equipo", Toast.LENGTH_SHORT).show();
    }

    private boolean hasPermission(String p) {
        return checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED;
    }

    // --- Voz nativa: graba con AudioRecord y devuelve un WAV por g3VoiceResult -----------------------
    void startVoice() {
        if (micThread != null) return;   // ya está grabando
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            if (pendingVoice) return;   // ya hay una petición en curso: no repetirla
            pendingVoice = true;
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC);
            return;   // si lo conceden, empieza a grabar solo; si no, se avisa a la web
        }
        beginRecording();
    }

    private void beginRecording() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            voiceResult(null, "Permiso de micrófono denegado");
            return;
        }
        try {
            int rate = 16000;
            int buf = Math.max(AudioRecord.getMinBufferSize(rate, AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT), 3200);
            mic = new AudioRecord(MediaRecorder.AudioSource.MIC, rate,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, buf);
            if (mic.getState() != AudioRecord.STATE_INITIALIZED) {
                mic.release();
                mic = null;
                voiceResult(null, "No se pudo abrir el micrófono");
                return;
            }
            pcm = new ByteArrayOutputStream();
            micStart = System.currentTimeMillis();
            mic.startRecording();
            final AudioRecord rec = mic;
            final ByteArrayOutputStream sink = pcm;
            final int chunk = buf / 2;
            Thread t = new Thread(() -> {
                short[] tmp = new short[chunk];
                while (micThread == Thread.currentThread() && rec.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                    int n = rec.read(tmp, 0, tmp.length);
                    for (int i = 0; i < n; i++) {   // PCM 16 bits, little-endian
                        sink.write(tmp[i] & 0xFF);
                        sink.write((tmp[i] >> 8) & 0xFF);
                    }
                    if (System.currentTimeMillis() - micStart >= MAX_VOICE_MS) {
                        runOnUiThread(() -> stopVoice());   // tope de 5 minutos
                        break;
                    }
                }
            }, "g3voz");
            micThread = t;
            t.start();
        } catch (Exception e) {
            cleanupMic();
            voiceResult(null, "No se pudo abrir el micrófono");
        }
    }

    void stopVoice() {
        final Thread t = micThread;
        if (t == null) {
            voiceResult(null, "No se estaba grabando");
            return;
        }
        micThread = null;   // el bucle de grabación termina al verlo
        if (mic != null) {
            try {
                mic.stop();
            } catch (Exception ignored) {
            }
        }
        new Thread(() -> {
            try {
                t.join(2000);
            } catch (InterruptedException ignored) {
            }
            byte[] data = pcm == null ? new byte[0] : pcm.toByteArray();
            cleanupMic();
            final String b64 = data.length >= 100 ? wavBase64(data) : null;
            final String err = data.length >= 100 ? null : "La grabación salió vacía";
            runOnUiThread(() -> voiceResult(b64, err));
        }).start();
    }

    private void cleanupMic() {
        if (mic != null) {
            try {
                mic.release();
            } catch (Exception ignored) {
            }
            mic = null;
        }
        pcm = null;
    }

    /** Devuelve el audio a la página: window.g3VoiceResult('<base64 WAV>') o (null, 'error'). */
    private void voiceResult(String b64, String err) {
        String js = err != null
                ? "if(window.toast)window.toast(" + JSONObject.quote(err) + ",7000);else if(window.g3VoiceResult)window.g3VoiceResult('');"
                : "window.g3VoiceResult('" + b64 + "')";
        web.evaluateJavascript(js, null);
    }

    /** WAV en memoria: cabecera de 44 bytes + PCM 16 kHz mono 16 bit. */
    private static String wavBase64(byte[] pcmData) {
        byte[] wav = new byte[44 + pcmData.length];
        putStr(wav, 0, "RIFF");
        putInt(wav, 4, wav.length - 8);
        putStr(wav, 8, "WAVE");
        putStr(wav, 12, "fmt ");
        putInt(wav, 16, 16);            // tamaño del bloque fmt
        putShort(wav, 20, (short) 1);   // PCM
        putShort(wav, 22, (short) 1);   // mono
        putInt(wav, 24, 16000);         // frecuencia
        putInt(wav, 28, 32000);         // bytes/segundo
        putShort(wav, 32, (short) 2);   // alineación de bloque
        putShort(wav, 34, (short) 16);  // bits
        putStr(wav, 36, "data");
        putInt(wav, 40, pcmData.length);
        System.arraycopy(pcmData, 0, wav, 44, pcmData.length);
        return android.util.Base64.encodeToString(wav, android.util.Base64.NO_WRAP);
    }

    private static void putStr(byte[] b, int at, String s) {
        for (int i = 0; i < s.length(); i++) b[at + i] = (byte) s.charAt(i);
    }

    private static void putInt(byte[] b, int at, int v) {
        b[at] = (byte) v;
        b[at + 1] = (byte) (v >> 8);
        b[at + 2] = (byte) (v >> 16);
        b[at + 3] = (byte) (v >> 24);
    }

    private static void putShort(byte[] b, int at, short v) {
        b[at] = (byte) v;
        b[at + 1] = (byte) (v >> 8);
    }

    // --- «Compartir con G3G3AI»: entrega lo compartido a la página cuando ya está cargada -------------
    private void deliverShare() {
        new Thread(() -> {
            final String payload = ShareActivity.loadPending(this);   // entrega única; limpia la caché si caducó
            if (payload == null) return;
            // La página puede tardar un poco en definir g3Share: se reintenta durante unos segundos
            String js = "(function t(n){if(window.g3Share){window.g3Share(" + payload
                    + ");}else if(n<60){setTimeout(function(){t(n+1)},250);}})(0)";
            runOnUiThread(() -> {
                if (!isFinishing()) web.evaluateJavascript(js, null);
            });
        }).start();
    }

    // --- Selector de archivos / cámara ------------------------------------------------------
    private void openChooser(WebChromeClient.FileChooserParams params) {
        Intent pick = params.createIntent();
        pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE);
        String[] types = params.getAcceptTypes();
        boolean images = types == null || types.length == 0 || (types.length == 1 && types[0].isEmpty());
        for (String t : types == null ? new String[0] : types) if (t.startsWith("image")) images = true;

        List<Intent> extra = new ArrayList<>();
        cameraUri = null;
        if (images) {
            try {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Images.Media.DISPLAY_NAME, "G3G3AI_" + System.currentTimeMillis() + ".jpg");
                cv.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
                if (Build.VERSION.SDK_INT >= 29) cv.put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/G3G3AI");
                cameraUri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
                Intent cam = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                cam.putExtra(MediaStore.EXTRA_OUTPUT, cameraUri);
                cam.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                extra.add(cam);
            } catch (Exception e) {
                cameraUri = null;  // sin cámara o sin almacenamiento: sólo selector de archivos
            }
        }
        Intent target;
        if (params.isCaptureEnabled() && !extra.isEmpty()) {
            target = extra.get(0);  // <input capture>: abrir la cámara directamente
        } else {
            target = Intent.createChooser(pick, "Elegir archivo");
            if (!extra.isEmpty()) target.putExtra(Intent.EXTRA_INITIAL_INTENTS, extra.toArray(new Intent[0]));
        }
        try {
            startActivityForResult(target, REQ_FILES);
        } catch (ActivityNotFoundException e) {
            fileCallback.onReceiveValue(null);
            fileCallback = null;
            Toast.makeText(this, "No hay ninguna app para elegir archivos", Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_FILES || fileCallback == null) return;
        Uri[] result = null;
        if (resultCode == RESULT_OK) {
            if (data != null && data.getClipData() != null) {
                int n = data.getClipData().getItemCount();
                result = new Uri[n];
                for (int i = 0; i < n; i++) result[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data != null && data.getData() != null) {
                result = new Uri[]{data.getData()};
            } else if (cameraUri != null && hasContent(cameraUri)) {
                result = new Uri[]{cameraUri};
            }
        }
        if (result == null && cameraUri != null && !hasContent(cameraUri)) {
            getContentResolver().delete(cameraUri, null, null);  // foto cancelada
        }
        fileCallback.onReceiveValue(result);
        fileCallback = null;
    }

    private boolean hasContent(Uri uri) {
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            return in != null && in.read() != -1;
        } catch (Exception e) {
            return false;
        }
    }

    // --- Descargas (con la cookie de sesión) ------------------------------------------------
    private void download(String url, String userAgent, String contentDisposition, String mimeType) {
        if (url.startsWith("blob:") || url.startsWith("data:")) {
            Toast.makeText(this, "Este contenido no se puede descargar desde la app", Toast.LENGTH_SHORT).show();
            return;
        }
        try {
            String name = URLUtil.guessFileName(url, contentDisposition, mimeType);
            DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url));
            r.addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url));
            r.addRequestHeader("User-Agent", userAgent);
            r.setMimeType(mimeType);
            r.setTitle(name);
            r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            ((DownloadManager) getSystemService(DOWNLOAD_SERVICE)).enqueue(r);
            Toast.makeText(this, "Descargando " + name, Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, "No se pudo descargar: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    // --- Pantalla de error (chat directo) ---------------------------------------------------
    private View buildErrorView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.parseColor("#FAF9F5"));
        int p = Math.round(24 * getResources().getDisplayMetrics().density);
        box.setPadding(p, p, p, p);
        errorText = new TextView(this);
        errorText.setTextSize(15);
        errorText.setTextColor(Color.parseColor("#1F1E1D"));
        errorText.setGravity(Gravity.CENTER);
        box.addView(errorText);
        TextView retry = new TextView(this);
        retry.setText("Reintentar");
        retry.setTextColor(Color.WHITE);
        retry.setBackgroundColor(Color.parseColor("#C2603F"));
        retry.setPadding(p, p / 2, p, p / 2);
        retry.setOnClickListener(v -> { errorView.setVisibility(View.GONE); web.reload(); });
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = p;
        box.addView(retry, lp);
        TextView change = new TextView(this);
        change.setText("Cambiar de equipo");
        change.setTextColor(Color.parseColor("#C2603F"));
        change.setPadding(p, p / 2, p, p / 2);
        change.setOnClickListener(v -> backToServers());
        box.addView(change);
        return box;
    }

    // --- Pantalla «Reconectando…» / sin respuesta -------------------------------------------
    private View buildReconnectView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(Color.parseColor("#FAF9F5"));
        int p = Math.round(24 * getResources().getDisplayMetrics().density);
        box.setPadding(p, p, p, p);
        reconnectText = new TextView(this);
        reconnectText.setText("Reconectando…");
        reconnectText.setTextSize(17);
        reconnectText.setTextColor(Color.parseColor("#1F1E1D"));
        reconnectText.setGravity(Gravity.CENTER);
        box.addView(reconnectText);
        TextView sub = new TextView(this);
        sub.setText("El equipo no responde. Se probarán sus direcciones una a una (Wi-Fi y Tailscale).");
        sub.setTextSize(14);
        sub.setTextColor(Color.parseColor("#75716A"));
        sub.setGravity(Gravity.CENTER);
        sub.setPadding(0, p / 2, 0, 0);
        box.addView(sub);
        TextView wake = new TextView(this);
        wake.setText("⏻  Encender el PC");
        wake.setTextColor(Color.WHITE);
        wake.setGravity(Gravity.CENTER);
        wake.setBackgroundColor(Color.parseColor("#C2603F"));
        wake.setPadding(p, p / 2, p, p / 2);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = p;
        wake.setOnClickListener(v -> {
            List<Servers.Server> servers = Servers.load(this);
            if (serverIndex < 0 || serverIndex >= servers.size()) return;
            Wake.start(this, servers.get(serverIndex), () -> {
                // Ya responde: cargar de nuevo ahora mismo
                attempts = 0;
                reconnectView.setVisibility(View.GONE);
                if (reconnectRun != null) ui.removeCallbacks(reconnectRun);
                urlPos = urls.indexOf(baseUrl) >= 0 ? urls.indexOf(baseUrl) : 0;
                web.loadUrl(firstPage());
            });
        });
        box.addView(wake, lp);
        TextView change = new TextView(this);
        change.setText("Cambiar de equipo");
        change.setTextColor(Color.parseColor("#C2603F"));
        change.setPadding(p, p / 2, p, p / 2);
        change.setOnClickListener(v -> backToServers());
        box.addView(change);
        return box;
    }

    private void backToServers() {
        Intent i = new Intent(this, ServersActivity.class);
        i.putExtra("noauto", true);
        i.addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        startActivity(i);
        finish();
    }

    @Override
    public void onBackPressed() {
        if (errorView.getVisibility() == View.VISIBLE || reconnectView.getVisibility() == View.VISIBLE) {
            backToServers();
            return;
        }
        if (web.canGoBack()) web.goBack();
        else backToServers();
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        stopMonitor();   // viendo la app no hacen falta avisos del servicio
        if (!direct && reconnectView.getVisibility() == View.VISIBLE) reconnect();
    }

    @Override
    protected void onPause() {
        super.onPause();
        resumed = false;
        if (busy) startMonitor();   // el PC sigue respondiendo: vigilar en segundo plano
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_MIC) {
            pendingVoice = false;
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                beginRecording();
            } else {
                voiceResult(null, "Permiso de micrófono denegado");
            }
        }
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacksAndMessages(null);
        micThread = null;   // detiene la grabación si estaba en marcha
        if (mic != null) {
            try {
                mic.stop();
            } catch (Exception ignored) {
            }
        }
        cleanupMic();
        if (bridge != null) bridge.shutdown();
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
