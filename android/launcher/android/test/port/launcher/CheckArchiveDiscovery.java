package port.launcher;

import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

public class CheckArchiveDiscovery {
    private static void file(Path dir, String name) throws Exception { Files.write(dir.resolve(name), new byte[] {1}); }
    private static String names(List<File> files) {
        StringBuilder out = new StringBuilder();
        for (File file : files) { if (out.length() > 0) out.append(','); out.append(file.getName()); }
        return out.toString();
    }
    public static void main(String[] args) throws Exception {
        Path dir = java.nio.file.Paths.get(args[0]); Files.createDirectories(dir);
        file(dir, "ts2_game_data_md5_b.zip"); file(dir, "TS2_GAME_DATA_MD5_A.ZIP");
        file(dir, "ts2_cs_game_data_md5_c.zip"); file(dir, "ts2_ps_game_data_md5_d.zip");
        file(dir, "ts2_ls_game_data_md5_e.zip"); file(dir, "ts2_cs_game_data_md5_x.zip.part");
        file(dir, "ts2_cs_game_data_md5_x.txt"); file(dir, "sims2-saves-20261219-123456.zip");
        Files.createDirectory(dir.resolve("ts2_cs_game_data_md5_folder.zip"));
        Map<String,String> prefixes = new LinkedHashMap<>();
        prefixes.put("legacy", "ts2_game_data_md5_"); prefixes.put("castaway", "ts2_cs_game_data_md5_");
        prefixes.put("petstories", "ts2_ps_game_data_md5_"); prefixes.put("lifestories", "ts2_ls_game_data_md5_");
        Map<String,List<File>> found = ArchiveDiscovery.find(dir.toFile(), prefixes, Collections.singleton("castaway"));
        assert names(ArchiveDiscovery.forEdition(found,"legacy")).equals("TS2_GAME_DATA_MD5_A.ZIP,ts2_game_data_md5_b.zip");
        assert ArchiveDiscovery.forEdition(found,"castaway").isEmpty();
        assert names(ArchiveDiscovery.forEdition(found,"petstories")).equals("ts2_ps_game_data_md5_d.zip");
        assert names(ArchiveDiscovery.forEdition(found,"lifestories")).equals("ts2_ls_game_data_md5_e.zip");
        found = ArchiveDiscovery.find(dir.toFile(), prefixes, new HashSet<>(Arrays.asList("legacy", "petstories", "lifestories")));
        assert found.size()==1 && names(ArchiveDiscovery.forEdition(found,"castaway")).equals("ts2_cs_game_data_md5_c.zip");
        assert ArchiveDiscovery.find(dir.toFile(), prefixes, prefixes.keySet()).isEmpty();
        assert ArchiveDiscovery.find(dir.resolve("missing").toFile(), prefixes, Collections.emptySet()).values().stream().allMatch(List::isEmpty);
        // A legacy-only spec uses its old global prefix for each active edition.
        Map<String,String> old = new LinkedHashMap<>(); old.put("legacy","ts2_game_data_md5_"); old.put("castaway","ts2_game_data_md5_");
        found = ArchiveDiscovery.find(dir.toFile(), old, Collections.singleton("legacy"));
        assert ArchiveDiscovery.forEdition(found,"castaway").size()==2 && ArchiveDiscovery.forEdition(found,"legacy").isEmpty();
        System.out.println("PASS per-edition archive discovery, ready filtering, sorting and legacy fallback");
    }
}
