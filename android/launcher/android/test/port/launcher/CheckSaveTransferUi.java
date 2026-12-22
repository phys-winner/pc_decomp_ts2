package port.launcher;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class CheckSaveTransferUi {
    private static String arguments(String text) {
        Matcher matcher = Pattern.compile("%(?:[0-9]+\\$)?[sd]").matcher(text);
        StringBuilder result = new StringBuilder();
        while (matcher.find()) result.append(matcher.group()).append(';');
        return result.toString();
    }
    private static void save(Path profile, String documents) throws Exception {
        Path file = profile.resolve(documents).resolve("Neighborhoods/N001/family.package");
        Files.createDirectories(file.getParent()); Files.write(file, new byte[] {1});
    }
    public static void main(String[] args) throws Exception {
        assert SaveTransferTexts.WORDS.length == Texts.LANGUAGES.length;
        String[] english = SaveTransferTexts.WORDS[0];
        for (int i = 0; i < Texts.LANGUAGES.length; ++i) {
            Locale.setDefault(Locale.forLanguageTag(Texts.LANGUAGES[i])); Texts.reset();
            String[] words = SaveTransferTexts.WORDS[i]; assert words.length == 10;
            for (int j = 0; j < words.length; ++j) {
                assert !words[j].trim().isEmpty() && arguments(words[j]).equals(arguments(english[j])) : Texts.LANGUAGES[i] + " " + j;
                assert Texts.t(null, Texts.SAVE_EXPORT + j).equals(words[j]);
                if (i != 0) assert !words[j].equals(english[j]) : Texts.LANGUAGES[i] + " " + j;
            }
            String row = Texts.fmt(null, Texts.SAVE_EDITION_ROW, "EDITION", 7L, "SIZE", "DATE");
            assert row.contains("EDITION") && row.contains("7") && row.contains("SIZE") && row.contains("DATE");
            String partial = Texts.fmt(null, Texts.SAVE_PARTIAL, "DONE", "FAIL", "CAUSE");
            assert partial.contains("DONE") && partial.contains("FAIL") && partial.contains("CAUSE");
            assert Texts.fmt(null, Texts.SAVE_EXPORTED, "PATH").contains("PATH");
            assert Texts.fmt(null, Texts.SAVE_REPLACE, "BACKUP").contains("BACKUP");
            String zipAdvice = Texts.t(null, Texts.MISPLACED_ZIP_ADVICE);
            assert !zipAdvice.trim().isEmpty() && arguments(zipAdvice).isEmpty();
            if (i != 0) assert !zipAdvice.equals(SaveTransferTexts.get(0, 10));
        }
        List<String> editions = Arrays.asList("legacy", "castaway", "petstories", "lifestories");
        assert SaveChoices.selected(editions, new boolean[] {true, false, true, false}).equals(Arrays.asList("legacy", "petstories"));
        SaveImport.Plan first = new SaveImport.Plan(SaveImport.EDITIONS[0], "userdata", "", false);
        SaveImport.Plan second = new SaveImport.Plan(SaveImport.EDITIONS[1], "castaway-userdata", "", false);
        assert SaveChoices.selected(Arrays.asList(first, second), new boolean[] {false, true}).get(0) == second;
        SaveExport.Source exportFirst = new SaveExport.Source("legacy", new java.io.File("userdata"), 1, 2, 3);
        SaveExport.Source exportSecond = new SaveExport.Source("castaway", new java.io.File("castaway-userdata"), 4, 5, 6);
        assert SaveChoices.selected(Arrays.asList(exportFirst, exportSecond), new boolean[] {true, false}).get(0) == exportFirst;
        assert SaveChoices.selected(editions, new boolean[] {false, false, false, false}).isEmpty();
        assert !SaveChoices.any(new boolean[] {false, false}) && SaveChoices.any(new boolean[] {false, true});
        try { SaveChoices.selected(editions, new boolean[] {true}); throw new AssertionError("length accepted"); }
        catch (IllegalArgumentException expected) { }
        Path root = java.nio.file.Paths.get(args[0], "Sims2"); Files.createDirectories(root);
        String legacy = "Documents/EA Games/The Sims 2 Legacy";
        String cs = "Documents/Electronic Arts/The Sims Castaway Stories";
        save(root.resolve("userdata"), legacy);
        save(root.resolve("wrong/userdata"), legacy);
        save(root.resolve("wrong/castaway-userdata"), cs);
        save(root.resolve("direct/castaway-userdata"), "The Sims Castaway Stories");
        Files.createDirectories(root.resolve("castaway-userdata"));
        Path oldProfile = root.resolve("wrong/userdata");
        try { Files.setLastModifiedTime(oldProfile, java.nio.file.attribute.FileTime.fromMillis(-315619200000L)); }
        catch (java.io.IOException | UnsupportedOperationException ignored) { }
        long oldTime = Files.getLastModifiedTime(oldProfile).toMillis();
        List<MisplacedSaves.Finding> found = MisplacedSaves.scan(root.toFile(), Long.MAX_VALUE, () -> 0L);
        assert found.size() == 3 : found.size();
        for (MisplacedSaves.Finding item : found) {
            if (item.edition.equals("legacy")) { assert item.destinationHasSaves; assert item.modified == oldTime; assert !item.importOnly; }
            else if (item.edition.equals("castaway")) {
                assert !item.destinationHasSaves;
                assert item.importOnly == item.found.toPath().startsWith(root.resolve("direct").toAbsolutePath());
            }
            else throw new AssertionError(item.edition);
        }
        System.out.println("PASS 21 translations, format arguments, edition selection and misplaced destination status");
    }
}
