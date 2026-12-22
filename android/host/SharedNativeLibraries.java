package org.sims2.port;

import android.content.Context;
import android.os.Process;
import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.Reader;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Prepare a complete DT_NEEDED group before loading its state-owning root. */
final class SharedNativeLibraries {
    private static final ThreadLocal<Boolean> active = new ThreadLocal<Boolean>();
    private static volatile Map<String, String[]> graph;
    private SharedNativeLibraries() { }

    static Map<String, String[]> parse(Reader source) throws IOException {
        Map<String, String[]> result = new HashMap<String, String[]>();
        BufferedReader reader = new BufferedReader(source);
        String line;
        while ((line = reader.readLine()) != null) {
            line = line.trim();
            if (line.length() == 0 || line.startsWith("#")) continue;
            String[] fields = line.split("\\s+");
            for (String field : fields) if (!field.matches("[A-Za-z0-9_]+"))
                throw new IOException("invalid shared native name: " + field);
            if (result.containsKey(fields[0])) throw new IOException("duplicate native root: " + fields[0]);
            String[] dependencies = new String[fields.length - 1];
            System.arraycopy(fields, 1, dependencies, 0, dependencies.length);
            result.put(fields[0], dependencies);
        }
        for (String root : result.keySet()) order(result, root);
        return result;
    }

    private static Map<String, String[]> graph(Context context) throws IOException {
        Map<String, String[]> result = graph;
        if (result != null) return result;
        synchronized (SharedNativeLibraries.class) {
            if (graph == null) {
                String path = Process.is64Bit() ? "native/dependencies.txt" : "native/armeabi-v7a/dependencies.txt";
                Reader source = new InputStreamReader(context.getAssets().open(path), "US-ASCII");
                try { graph = parse(source); } finally { source.close(); }
            }
            return graph;
        }
    }

    private static void visit(Map<String, String[]> bindings, String root, Set<String> seen,
                              Set<String> visiting, List<String> result) throws IOException {
        if (seen.contains(root)) return;
        if (!visiting.add(root)) throw new IOException("native dependency cycle: " + root);
        String[] dependencies = bindings.get(root);
        if (dependencies != null) for (String child : dependencies) {
            if (!bindings.containsKey(child)) throw new IOException("missing native dependency: " + child);
            visit(bindings, child, seen, visiting, result);
        }
        visiting.remove(root); seen.add(root); result.add(root);
    }

    static List<String> order(Map<String, String[]> bindings, String root) throws IOException {
        List<String> result = new ArrayList<String>();
        visit(bindings, root, new HashSet<String>(), new HashSet<String>(), result);
        if (!result.isEmpty()) result.remove(result.size() - 1);
        return result;
    }

    static String root(Context context, String requested) throws IOException {
        if ("sims2".equals(requested) && "CastawayActivity".equals(context.getClass().getSimpleName())
                && graph(context).containsKey("simscs")) return "simscs";
        return requested;
    }

    static boolean needsUnpack(Context context, String library) {
        if (Boolean.TRUE.equals(active.get())) return false;
        active.set(Boolean.TRUE);
        try {
            library = root(context, library);
            for (String child : order(graph(context), library))
                if (NativeLibrary.needsUnpack(context, child)) return true;
            return false;
        } catch (IOException error) {
            return true; // prepare reports the actionable dependency error.
        } finally { active.remove(); }
    }

    static void prepare(Context context, String library) throws IOException {
        if (Boolean.TRUE.equals(active.get())) return;
        active.set(Boolean.TRUE);
        try {
            library = root(context, library);
            for (String child : order(graph(context), library)) {
                File file = NativeLibrary.prepare(context, child);
                if (file != null && !file.setReadOnly()) throw new IOException("cannot protect " + file);
            }
        } finally { active.remove(); }
        // State-importing dependencies are deliberately not preloaded. Loading
        // the selected root resolves the whole group with its protected state.
    }
}
