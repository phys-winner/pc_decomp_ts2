package port.launcher;

import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class CheckModCheckUi {
    private static String arguments(String text) {
        Matcher matcher = Pattern.compile("%(?:[0-9]+\\$)?[ds]").matcher(text);
        StringBuilder result = new StringBuilder();
        while (matcher.find()) result.append(matcher.group()).append(';');
        return result.toString();
    }

    private static boolean slavic(int language) { return language == 1 || language == 3 || language == 12; }

    public static void main(String[] args) throws Exception {
        if (args.length > 0) {
            switch (args[0]) {
            case "finnish":
                for (String text : ModCheckTexts.PLURALS[ModCheckTexts.PAIR][8]) assert !text.contains("kansasta");
                break;
            case "polish": assert ModCheckTexts.forms(3, 21) == 2 && ModCheckTexts.forms(3, 101) == 2; break;
            case "czech": assert ModCheckTexts.forms(12, 21) == 2 && ModCheckTexts.forms(12, 22) == 2; break;
            case "winner":
                for (String[] language : ModCheckTexts.PLURALS[ModCheckTexts.PAIR])
                    for (String text : language) assert !text.contains("%2$s") : "unknown winner must not be named";
                break;
            default:
                int language = Integer.parseInt(args[0]);
                String[] starts = {"These two files", "Эти два файла", "Diese beiden Dateien", "Te dwa pliki", "Ces deux fichiers",
                    "Questi due file", "Estos dos archivos", "De här två filerna", "Nämä kaksi tiedostoa", "Deze twee bestanden",
                    "Disse to filer", "Estes dois arquivos", "Tyto dva soubory", "この2つのファイル", "이 두 파일", "这两个文件",
                    "這兩個檔案", "ไฟล์สองไฟล์นี้", "Disse to filene", "Estes dois ficheiros", "Ez a két fájl"};
                assert ModCheckTexts.get(language, ModCheckTexts.PAIR_SAME).startsWith(starts[language]);
            }
            System.out.println("PASS text regression " + args[0]); return;
        }
        assert ModCheckTexts.WORDS.length == 20 && ModCheckTexts.KIND_WORDS.length == Texts.LANGUAGES.length;
        assert ModCheckTexts.PLURALS.length == 4 && ModCheckTexts.PLURALS[ModCheckTexts.PAIR][0].length == 2;
        String englishPair = arguments(ModCheckTexts.PLURALS[ModCheckTexts.PAIR][0][0]);
        // WORDS[id][language]: every row complete, placeholders equal to English, translations differ
        for (int id = 0; id < ModCheckTexts.WORDS.length; ++id) {
            String[] translations = ModCheckTexts.WORDS[id];
            assert translations.length == Texts.LANGUAGES.length : "row " + id;
            for (int i = 0; i < Texts.LANGUAGES.length; ++i) {
                String text = translations[i];
                assert !text.trim().isEmpty() && arguments(text).equals(arguments(translations[0]))
                    : Texts.LANGUAGES[i] + " " + id;
                assert ModCheckTexts.get(i, id).equals(text) : Texts.LANGUAGES[i] + " get " + id;
                if (i != 0) assert !text.equals(translations[0]) : Texts.LANGUAGES[i] + " " + id;
            }
        }
        for (int i = 0; i < Texts.LANGUAGES.length; ++i) {
            Locale.setDefault(Locale.forLanguageTag(Texts.LANGUAGES[i]));
            Texts.reset();
            for (int id = 0; id < ModCheckTexts.WORDS.length; ++id)
                assert ModCheckTexts.t(null, id).equals(ModCheckTexts.WORDS[id][i]) : Texts.LANGUAGES[i] + " t " + id;
            assert ModCheckTexts.KIND_WORDS[i].length == 8;
            for (String kind : ModCheckTexts.KIND_WORDS[i]) assert !kind.trim().isEmpty();
            int formCount = slavic(i) ? 3 : 2;
            for (int p = 0; p < ModCheckTexts.PLURALS.length; ++p) {
                String[][] table = ModCheckTexts.PLURALS[p];
                assert table.length == Texts.LANGUAGES.length;
                String[] variants = table[i];
                assert variants.length == formCount : Texts.LANGUAGES[i] + " plural " + p;
                for (String variant : variants) {
                    String expected = p == ModCheckTexts.PAIR ? englishPair : arguments(table[0][0]);
                    assert !variant.trim().isEmpty() && arguments(variant).equals(expected)
                        : Texts.LANGUAGES[i] + " plural " + p;
                }
                // every form the language can produce formats with the count
                for (int count : new int[] {0, 1, 2, 5, 21, 100}) {
                    String raw = ModCheckTexts.pluralText(i, p, count);
                    Object[] fill = new Object[] {count};
                    assert !String.format(Locale.forLanguageTag(Texts.LANGUAGES[i]), raw, fill).isEmpty()
                        : Texts.LANGUAGES[i] + " fmt " + p;
                    if (p == ModCheckTexts.PAIR) assert !raw.contains("%2$s") : "unknown winner must not be named";
                }
            }
            String main = String.format(Locale.forLanguageTag(Texts.LANGUAGES[i]),
                ModCheckTexts.pluralText(i, ModCheckTexts.MAIN, 3), 3);
            assert main.contains("3") : Texts.LANGUAGES[i] + " main";
        }
        // plural rules
        assert ModCheckTexts.forms(1, 1) == 0 && ModCheckTexts.forms(1, 2) == 1 && ModCheckTexts.forms(1, 5) == 2
            && ModCheckTexts.forms(1, 11) == 2 && ModCheckTexts.forms(1, 21) == 0 && ModCheckTexts.forms(1, 22) == 1;
        assert ModCheckTexts.forms(3, 2) == 1 && ModCheckTexts.forms(3, 5) == 2 && ModCheckTexts.forms(3, 22) == 1;
        assert ModCheckTexts.forms(12, 2) == 1 && ModCheckTexts.forms(12, 5) == 2 && ModCheckTexts.forms(12, 1) == 0;
        assert ModCheckTexts.forms(0, 1) == 0 && ModCheckTexts.forms(0, 2) == 1 && ModCheckTexts.forms(0, 0) == 1;
        assert ModCheckTexts.forms(4, 0) == 0 && ModCheckTexts.forms(4, 1) == 0 && ModCheckTexts.forms(4, 2) == 1;
        assert ModCheckTexts.forms(11, 2) == 1 && ModCheckTexts.forms(19, 1) == 0;
        assert ModCheckTexts.forms(3, 21) == 2 && ModCheckTexts.forms(3, 101) == 2
            && ModCheckTexts.forms(3, 12) == 2 && ModCheckTexts.forms(3, 102) == 1 : "Polish exact singular";
        assert ModCheckTexts.forms(12, 21) == 2 && ModCheckTexts.forms(12, 22) == 2
            && ModCheckTexts.forms(12, 102) == 2 && ModCheckTexts.forms(12, 4) == 1 : "Czech exact few";
        String[] duplicateStarts = {"These two files", "Эти два файла", "Diese beiden Dateien", "Te dwa pliki",
            "Ces deux fichiers", "Questi due file", "Estos dos archivos", "De här två filerna", "Nämä kaksi tiedostoa",
            "Deze twee bestanden", "Disse to filer", "Estes dois arquivos", "Tyto dva soubory", "この2つのファイル",
            "이 두 파일", "这两个文件", "這兩個檔案", "ไฟล์สองไฟล์นี้", "Disse to filene", "Estes dois ficheiros", "Ez a két fájl"};
        for (int language = 0; language < duplicateStarts.length; language++)
            assert ModCheckTexts.get(language, ModCheckTexts.PAIR_SAME).startsWith(duplicateStarts[language])
                : "duplicate guidance must describe two files: " + Texts.LANGUAGES[language];
        for (String text : ModCheckTexts.PLURALS[ModCheckTexts.PAIR][8]) assert !text.contains("kansasta");
        // ignore list round trip
        Set<String> keys = new LinkedHashSet<>(Arrays.asList(
            "a.package\nb.package", "one.package\none.package", "верх/мод.package\nнижний/мод.package"));
        assert ModCheck.parseIgnored(ModCheck.encodeIgnored(keys)).equals(keys);
        assert ModCheck.parseIgnored("").isEmpty();
        assert ModCheck.stateName("legacy").equals("modcheck-legacy");
        // state storage: the launcher's private property store, keyed per edition
        java.nio.file.Path dir = java.nio.file.Files.createTempDirectory("modcheck");
        assert State.update(dir.toFile(), "modcheck-castaway", values ->
            values.setProperty("ignored", ModCheck.encodeIgnored(keys)));
        assert ModCheck.parseIgnored(State.read(dir.toFile(), "modcheck-castaway").getProperty("ignored", "")).equals(keys);
        assert State.update(dir.toFile(), "modcheck-castaway", values -> values.remove("ignored"));
        assert ModCheck.parseIgnored(State.read(dir.toFile(), "modcheck-castaway").getProperty("ignored", "")).isEmpty();
        // downloads folders of every edition, including a QA profile
        java.io.File root = java.nio.file.Files.createTempDirectory("sims2").toFile();
        assert ModCheck.downloadsFolder(root, "legacy", null).equals(
            new java.io.File(root, "userdata/Documents/EA Games/The Sims 2 Legacy/Downloads"));
        assert ModCheck.downloadsFolder(root, "castaway", "userdata-qa-g153-x").equals(
            new java.io.File(root, "castaway-userdata-qa-g153-x/Documents/Electronic Arts/The Sims Castaway Stories/Downloads"));
        assert ModCheck.downloadsFolder(root, "petstories", null).equals(
            new java.io.File(root, "petstories-userdata/Documents/Electronic Arts/The Sims Pet Stories/Downloads"));
        assert ModCheck.downloadsFolder(root, "lifestories", null).equals(
            new java.io.File(root, "lifestories-userdata/Documents/Electronic Arts/The Sims Life Stories/Downloads"));
        assert ModCheck.supported("legacy") && ModCheck.supported("lifestories") && !ModCheck.supported("unknown");
        System.out.println("PASS 21 languages complete, placeholders and plurals equal, ignore list and state round trip, downloads folders");
    }
}
