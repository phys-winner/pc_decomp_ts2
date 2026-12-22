package port.launcher;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** Lists matching Downloads archives only for editions whose files are not ready. */
final class ArchiveDiscovery {
    private ArchiveDiscovery() { }

    static Map<String, List<File>> find(File downloads, Map<String, String> prefixes, Set<String> ready) {
        Map<String, List<File>> result = new LinkedHashMap<>();
        for (Map.Entry<String, String> entry : prefixes.entrySet())
            if (!ready.contains(entry.getKey()) && entry.getValue() != null && !entry.getValue().isEmpty())
                result.put(entry.getKey(), new ArrayList<>());
        if (result.isEmpty()) return result;
        File[] files = downloads.listFiles();
        if (files == null) return result;
        Arrays.sort(files, java.util.Comparator.comparing(File::getName, String.CASE_INSENSITIVE_ORDER)
            .thenComparing(File::getName));
        for (File file : files) {
            String name = file.getName().toLowerCase(Locale.ROOT);
            if (!name.endsWith(".zip") || !file.isFile() || !file.canRead()) continue;
            for (Map.Entry<String, List<File>> entry : result.entrySet()) {
                String prefix = prefixes.get(entry.getKey()).toLowerCase(Locale.ROOT);
                if (name.startsWith(prefix)) entry.getValue().add(file);
            }
        }
        return result;
    }

    static List<File> forEdition(Map<String, List<File>> found, String edition) {
        List<File> files = found.get(edition);
        return files == null ? Collections.emptyList() : files;
    }
}
