package port.launcher;

import java.util.ArrayList;
import java.util.List;
import java.util.Properties;

/** Choices shared across editions. All migration changes are made in one State transaction. */
final class EditionChoices {
    static final String VERSION = "shared-edition-choices.v1";
    static final String RENDERER = "renderer.global", INTRO = "intro.global";
    static final String LANGUAGE = "option.global_game_language";

    private EditionChoices() { }

    static String optionKey(Spec.Option option) { return "option." + (option.storageKey == null ? option.key : option.storageKey); }
    static String introKey(Spec spec, Spec.Distribution d) { return spec.sharedEditionSettings ? INTRO : "intro." + d.id; }

    /** Last selected edition first, then manifest order. Absent defaults never beat explicit values.
     *  Existing global choices always win. Retain old keys for rollback, but never read them again. */
    static void migrate(Properties values, Spec spec) {
        if (!spec.sharedEditionSettings || "1".equals(values.getProperty(VERSION))) return;
        List<Spec.Distribution> order = new ArrayList<>(spec.distributions);
        Spec.Distribution last = spec.distribution(values.getProperty("last", ""));
        if (last != null) { order.remove(last); order.add(0, last); }
        for (Spec.Distribution d : order) {
            String renderer = values.getProperty("renderer." + d.id);
            if (!values.containsKey(RENDERER) && spec.mode(renderer) != null)
                values.setProperty(RENDERER, spec.mode(renderer).id);
            String intro = values.getProperty("intro." + d.id);
            if ("0".equals(intro) || "1".equals(intro)) copy(values, "intro." + d.id, INTRO);
            for (Spec.Option option : spec.options(d.id)) {
                if (option.storageKey == null || option.storageKey.equals(option.key)) continue;
                String value = values.getProperty("option." + option.key);
                if (value != null && (option.choices.isEmpty() || option.choices.contains(value)))
                    copy(values, "option." + option.key, optionKey(option));
            }
        }
        values.setProperty(VERSION, "1");
    }

    private static void copy(Properties values, String old, String key) {
        if (!values.containsKey(key) && values.containsKey(old)) values.setProperty(key, values.getProperty(old));
    }

    static String language(String requested, List<String> available) {
        if (available.contains(requested)) return requested;
        if (available.contains("english") || available.isEmpty()) return "english";
        return available.get(0);
    }
}
