package port.launcher;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

public class CheckMisplacedSaves {
    private static void file(Path root, String profile, String documents, String file) throws IOException {
        Path p = root.resolve(profile).resolve(documents).resolve("Neighborhoods").resolve(file);
        Files.createDirectories(p.getParent());
        Files.write(p, new byte[] { 1 });
    }
    private static Set<String> paths(List<MisplacedSaves.Finding> findings, Path root) {
        Set<String> paths = new HashSet<>();
        for (MisplacedSaves.Finding finding : findings) {
            paths.add(root.toAbsolutePath().normalize().relativize(finding.found.toPath()).toString().replace('\\', '/'));
            assert finding.destination.equals(root.toAbsolutePath().normalize().resolve(
                    SaveImport.profile(root.toFile(), finding.edition, null).getName()).toFile());
            assert finding.modified == finding.found.lastModified();
        }
        return paths;
    }
    public static void main(String[] args) throws Exception {
        Path root = java.nio.file.Paths.get(args[0], "Sims2");
        Files.createDirectories(root);
        String legacy = "Documents/EA Games/The Sims 2 Legacy";
        String cs = "Documents/Electronic Arts/The Sims Castaway Stories";
        String ps = "Documents/Electronic Arts/The Sims Pet Stories";
        String ls = "Documents/Electronic Arts/The Sims Life Stories";
        file(root, "userdata", legacy, "N001/a.package"); // correct location
        file(root, "elsewhere/Sims2/userdata", legacy, "N001/a.package");
        file(root, "one/userdata", legacy, "N001/a.package");
        file(root, "userdata/userdata", legacy, "N001/a.package");
        file(root, "Sims2/userdata", legacy, "N001/a.package");
        file(root, "a/b/c/castaway-userdata", cs, "N001/a.package"); // depth 4
        file(root, "wrong/petstories-userdata", ps, "N001/a.package");
        file(root, "wrong/lifestories-userdata", ls, "N001/a.package");
        file(root, "one/two/three/four/userdata", legacy, "N001/a.package"); // depth 5
        file(root, "game/userdata", legacy, "N001/a.package");
        file(root, "castaway/userdata", legacy, "N001/a.package");
        file(root, "Backups/userdata", legacy, "N001/a.package");
        file(root, "userdata.before-import-123/userdata", legacy, "N001/a.package");
        file(root, "userdata.import-stage-123/userdata", legacy, "N001/a.package");
        file(root, "userdata-qa-foo/userdata", legacy, "N001/a.package");
        file(root, "only-cache/userdata", legacy, "Temp/a.package");
        file(root, "only-logs/userdata", legacy, "N001/a.log");
        Files.createDirectories(root.resolve("empty/userdata").resolve(legacy).resolve("Neighborhoods"));
        // A recognised profile's non-profile children are not searched.
        file(root, "userdata/wrapper/userdata", legacy, "N001/a.package");
        // No symlinks, even when the link points to real saves. Creating links may require Windows privileges.
        try { Files.createSymbolicLink(root.resolve("linked"), root.resolve("one")); }
        catch (UnsupportedOperationException | IOException | SecurityException ignored) { }
        List<MisplacedSaves.Finding> found = MisplacedSaves.scan(root.toFile(), Long.MAX_VALUE, () -> 0L);
        Set<String> expected = new HashSet<>(java.util.Arrays.asList("elsewhere/Sims2/userdata", "one/userdata",
            "userdata/userdata", "Sims2/userdata", "a/b/c/castaway-userdata", "wrong/petstories-userdata", "wrong/lifestories-userdata"));
        assert paths(found, root).equals(expected): paths(found, root);
        assert found.size() == expected.size();
        final long[] ticks = { 0 };
        assert MisplacedSaves.scan(root.toFile(), 10, () -> ticks[0]++).isEmpty();
        Thread.currentThread().interrupt();
        assert MisplacedSaves.scan(root.toFile(), Long.MAX_VALUE, () -> 0L).isEmpty();
        assert Thread.interrupted();
        Path many = java.nio.file.Paths.get(args[0], "many");
        Files.createDirectories(many);
        file(many, "wrapper/userdata", legacy, "N001/a.package");
        for (int i = 0; i < 1999; i++) Files.createFile(many.resolve("file" + i));
        assert MisplacedSaves.scan(many.toFile(), Long.MAX_VALUE, () -> 0L).size() == 1;
        Files.createFile(many.resolve("one-too-many"));
        assert MisplacedSaves.scan(many.toFile(), Long.MAX_VALUE, () -> 0L).isEmpty();
        System.out.println("PASS misplaced save positives, exclusions, depth, symlinks and budget");
    }
}
