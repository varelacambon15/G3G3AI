package com.g3g3ai.client;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Servidores G3G3AI guardados (PC, portátil...): nombre, direcciones (LAN y Tailscale, ordenadas),
 * MACs para Wake-on-LAN y contraseña. La primera dirección es la principal.
 */
final class Servers {
    static final class Server {
        String name;
        String url;             // dirección principal (la primera de urls)
        List<String> urls;      // todas las direcciones, ordenadas (LAN + Tailscale)
        String token;
        List<String> macs;      // MACs del servidor para Wake-on-LAN

        Server(String name, String url, String token) {
            this.name = name;
            this.url = url;
            this.urls = new ArrayList<>();
            this.urls.add(url);
            this.token = token;
            this.macs = new ArrayList<>();
        }

        Server(String name, List<String> urls, String token, List<String> macs) {
            this.name = name;
            this.urls = new ArrayList<>(urls);
            this.url = this.urls.isEmpty() ? "" : this.urls.get(0);
            this.token = token;
            this.macs = new ArrayList<>(macs);
        }
    }

    private static final String PREFS = "g3g3ai";

    private Servers() {}

    static List<Server> load(Context c) {
        List<Server> out = new ArrayList<>();
        try {
            JSONArray arr = new JSONArray(prefs(c).getString("servers", "[]"));
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.getJSONObject(i);
                List<String> urls = new ArrayList<>();
                JSONArray urlsArr = o.optJSONArray("urls");
                if (urlsArr != null) {
                    for (int j = 0; j < urlsArr.length(); j++) {
                        String u = urlsArr.optString(j).trim();
                        if (!u.isEmpty()) urls.add(u);
                    }
                }
                // Migración desde el formato viejo (una sola dirección): pasa a ser la primera
                if (urls.isEmpty()) urls.add(o.optString("url"));
                List<String> macs = new ArrayList<>();
                JSONArray macsArr = o.optJSONArray("macs");
                if (macsArr != null) {
                    for (int j = 0; j < macsArr.length(); j++) {
                        String m = macsArr.optString(j).trim();
                        if (!m.isEmpty()) macs.add(m);
                    }
                }
                out.add(new Server(o.optString("name"), urls, o.optString("token"), macs));
            }
        } catch (JSONException ignored) {
            // lista vacía si los datos están dañados
        }
        return out;
    }

    static void save(Context c, List<Server> list) {
        JSONArray arr = new JSONArray();
        try {
            for (Server s : list) {
                JSONArray urls = new JSONArray();
                for (String u : s.urls) urls.put(u);
                JSONArray macs = new JSONArray();
                for (String m : s.macs) macs.put(m);
                arr.put(new JSONObject()
                        .put("name", s.name)
                        .put("url", s.urls.isEmpty() ? s.url : s.urls.get(0))
                        .put("urls", urls)
                        .put("token", s.token)
                        .put("macs", macs));
            }
        } catch (JSONException ignored) {
            return;
        }
        prefs(c).edit().putString("servers", arr.toString()).apply();
    }

    /** ¿El equipo tiene esa dirección (entre todas las suyas)? */
    private static boolean hasUrl(Server s, String url) {
        for (String u : s.urls) if (u.equalsIgnoreCase(url)) return true;
        return false;
    }

    private static boolean listHasUrl(List<String> urls, String url) {
        for (String u : urls) if (u.equalsIgnoreCase(url)) return true;
        return false;
    }

    /** Añade el equipo o, si ya lo tienes (por cualquiera de sus direcciones), actualiza nombre y contraseña.
     *  Si la dirección con la que se conectó es nueva, pasa a ser la principal. Devuelve su posición. */
    static int upsert(Context c, String name, String url, String token) {
        List<Server> list = load(c);
        for (int i = 0; i < list.size(); i++) {
            Server s = list.get(i);
            if (hasUrl(s, url)) {
                if (name != null && !name.isEmpty()) s.name = name;
                s.token = token;
                if (!listHasUrl(s.urls, url)) {
                    s.urls.add(0, url);
                    s.url = url;
                }
                save(c, list);
                return i;
            }
        }
        list.add(new Server(name == null ? "" : name, url, token));
        save(c, list);
        return list.size() - 1;
    }

    /** Guarda las direcciones y MACs que trae /api/status (net.lan, net.tailscale, net.macs).
     *  Con servidores viejos (sin «net») no hace nada. */
    static void updateNetwork(Context c, int index, JSONObject net) {
        if (net == null || (!net.has("lan") && !net.has("tailscale") && !net.has("macs"))) return;
        List<Server> list = load(c);
        if (index < 0 || index >= list.size()) return;
        Server s = list.get(index);
        List<String> urls = new ArrayList<>(s.urls);
        for (String key : new String[]{"lan", "tailscale"}) {
            JSONArray arr = net.optJSONArray(key);
            if (arr == null) continue;
            for (int i = 0; i < arr.length(); i++) {
                String u = normalize(arr.optString(i));
                if (u.isEmpty() || listHasUrl(urls, u)) continue;
                urls.add(u);
            }
        }
        if (!urls.isEmpty()) {
            s.urls = urls;
            s.url = urls.get(0);
        }
        JSONArray macsArr = net.optJSONArray("macs");
        if (macsArr != null) {
            List<String> macs = new ArrayList<>();
            for (int i = 0; i < macsArr.length(); i++) {
                String m = macsArr.optString(i).trim();
                if (!m.isEmpty() && !macs.contains(m)) macs.add(m);
            }
            if (!macs.isEmpty()) s.macs = macs;
        }
        save(c, list);
    }

    /** Direcciones y MACs editadas a mano desde la ficha del equipo. */
    static void setAddresses(Context c, int index, List<String> urls, List<String> macs) {
        List<Server> list = load(c);
        if (index < 0 || index >= list.size()) return;
        Server s = list.get(index);
        List<String> clean = new ArrayList<>();
        for (String u : urls) {
            String n = normalize(u);
            if (!n.isEmpty() && !listHasUrl(clean, n)) clean.add(n);
        }
        if (!clean.isEmpty()) {
            s.urls = clean;
            s.url = clean.get(0);
        }
        List<String> cleanMacs = new ArrayList<>();
        for (String m : macs) {
            String t = m.trim();
            if (!t.isEmpty() && !cleanMacs.contains(t)) cleanMacs.add(t);
        }
        s.macs = cleanMacs;
        save(c, list);
    }

    /** La web ha cerrado sesión: se olvida la contraseña de ese equipo. */
    static void clearToken(Context c, int index) {
        List<Server> list = load(c);
        if (index < 0 || index >= list.size()) return;
        list.get(index).token = "";
        save(c, list);
    }

    static int lastIndex(Context c) {
        return prefs(c).getInt("last", -1);
    }

    static void setLast(Context c, int i) {
        prefs(c).edit().putInt("last", i).apply();
    }

    /** Acepta "192.168.1.50", "192.168.1.50:8800" o una URL completa. */
    static String normalize(String raw) {
        String u = raw.trim();
        if (u.isEmpty()) return u;
        if (!u.startsWith("http://") && !u.startsWith("https://")) u = "http://" + u;
        while (u.endsWith("/")) u = u.substring(0, u.length() - 1);
        String hostPart = u.replaceFirst("^https?://", "");
        if (!hostPart.contains(":") && !hostPart.contains("/")) u = u + ":8800";
        return u;
    }

    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }
}
