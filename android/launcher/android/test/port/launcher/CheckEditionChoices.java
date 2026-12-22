package port.launcher;

import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.*;

/** Host contracts use the production classes. Only the Android JSON constructor is bypassed. */
public final class CheckEditionChoices {
    private static void set(Object target, String name, Object value) throws Exception {
        Field field = target.getClass().getDeclaredField(name); field.setAccessible(true); field.set(target, value);
    }
    private static Spec fixture() throws Exception {
        Class<?> type = Class.forName("sun.misc.Unsafe"); Field field = type.getDeclaredField("theUnsafe"); field.setAccessible(true);
        Spec spec = (Spec)type.getMethod("allocateInstance", Class.class).invoke(field.get(null), Spec.class);
        set(spec, "sharedEditionSettings", true); set(spec, "defaultMode", "gles");
        set(spec, "distributions", new ArrayList<Spec.Distribution>());
        set(spec, "options", new ArrayList<Spec.Option>()); set(spec, "modes", new ArrayList<Spec.Mode>());
        String[] editions = {"legacy","castaway","petstories","lifestories"};
        String[] keys = {"game_language","castaway_language","petstories_language","lifestories_language"};
        for (int i = 0; i < editions.length; i++) {
            Spec.Distribution d = new Spec.Distribution(); d.id = editions[i]; d.renderers.add("gles"); spec.distributions.add(d);
            Spec.Option option = new Spec.Option(); option.key = keys[i]; option.storageKey = "global_game_language";
            option.only.add(d.id); option.choices.addAll(Arrays.asList("system","english","russian","german")); spec.options.add(option);
        }
        for (String id : Arrays.asList("gles","vulkan","vulkan-turnip","vulkan-panvk")) {
            Spec.Mode mode = new Spec.Mode(); mode.id = id; mode.kind = id.equals("gles") ? "gles" : id.replace("vulkan-", "");
            mode.vulkan = Renderers.apiVersion("1.0"); mode.probe = "version"; mode.needsBC = false;
            if (id.equals("vulkan-turnip")) mode.aliases.add("turnip"); spec.modes.add(mode);
        }
        return spec;
    }
    public static void main(String[] args) throws Exception {
        Spec spec = fixture(); Properties p = new Properties();
        p.setProperty("last", "petstories"); p.setProperty("renderer.legacy", "gles"); p.setProperty("renderer.petstories", "turnip");
        p.setProperty("option.game_language", "german"); p.setProperty("option.petstories_language", "russian");
        p.setProperty("intro.legacy", "0"); p.setProperty("intro.petstories", "1");
        p.setProperty("turnip.driver", "custom.zip"); p.setProperty("panvk.driver", "custom-pan.zip");
        EditionChoices.migrate(p, spec);
        assert p.getProperty(EditionChoices.RENDERER).equals("vulkan-turnip");
        assert p.getProperty(EditionChoices.LANGUAGE).equals("russian");
        assert p.getProperty(EditionChoices.INTRO).equals("1");
        assert p.getProperty("turnip.driver").equals("custom.zip") && p.getProperty("panvk.driver").equals("custom-pan.zip");
        java.io.File state = Paths.get(args[0]).getParent().resolve("state").toFile(); assert state.mkdirs();
        assert State.update(state, State.CHOICES, saved -> { saved.putAll(p); });
        assert State.read(state, State.CHOICES).getProperty(EditionChoices.LANGUAGE).equals("russian");
        assert State.update(state, State.CHOICES, saved -> { saved.setProperty("last", "legacy"); EditionChoices.migrate(saved, spec); });
        assert State.read(state, State.CHOICES).getProperty(EditionChoices.RENDERER).equals("vulkan-turnip");
        Properties before = new Properties(); before.putAll(p);
        p.setProperty("last", "legacy"); p.setProperty("renderer.legacy", "vulkan"); EditionChoices.migrate(p, spec);
        assert p.getProperty(EditionChoices.RENDERER).equals(before.getProperty(EditionChoices.RENDERER));
        assert p.getProperty(EditionChoices.LANGUAGE).equals("russian");
        for (String last : Arrays.asList("legacy","castaway","absent")) {
            Properties q = new Properties(); q.setProperty("last", last); q.setProperty("renderer.petstories", "vulkan");
            q.setProperty("option.castaway_language", "system"); EditionChoices.migrate(q, spec);
            assert q.getProperty(EditionChoices.RENDERER).equals("vulkan") : "Absent defaults beat explicit";
            assert q.getProperty(EditionChoices.LANGUAGE).equals("system");
        }
        Properties q = new Properties(); q.setProperty("last", "lifestories");
        q.setProperty("renderer.lifestories", "removed-mode"); q.setProperty("renderer.castaway", "vulkan");
        q.setProperty("intro.lifestories", "garbage"); q.setProperty("intro.castaway", "1");
        q.setProperty("option.lifestories_language", "garbage"); q.setProperty("option.game_language", "german");
        EditionChoices.migrate(q, spec);
        assert q.getProperty(EditionChoices.RENDERER).equals("vulkan"); assert q.getProperty(EditionChoices.LANGUAGE).equals("german");
        assert q.getProperty(EditionChoices.INTRO).equals("1");
        Properties empty = new Properties(); EditionChoices.migrate(empty, spec);
        assert !empty.containsKey(EditionChoices.LANGUAGE) && !empty.containsKey(EditionChoices.RENDERER);
        Properties global = new Properties(); global.setProperty(EditionChoices.RENDERER, "gles"); global.setProperty("renderer.legacy", "vulkan");
        global.setProperty(EditionChoices.LANGUAGE, "english"); global.setProperty("option.game_language", "russian");
        EditionChoices.migrate(global, spec);
        assert global.getProperty(EditionChoices.RENDERER).equals("gles") && global.getProperty(EditionChoices.LANGUAGE).equals("english");
        assert EditionChoices.language("russian", Arrays.asList("german","english")).equals("english");
        assert EditionChoices.language("russian", Arrays.asList("german","french")).equals("german");
        assert EditionChoices.language("russian", Arrays.asList("russian","english")).equals("russian");
        assert EditionChoices.language("russian", Collections.emptyList()).equals("english");
        for (String tag : Arrays.asList("zh-HK","pt-BR","pt-PT","nn-NO","xx")) {
            Locale.setDefault(Locale.forLanguageTag(tag));
            String expected = tag.equals("zh-HK") ? "tchinese" : tag.equals("pt-BR") ? "brazilian" : tag.equals("pt-PT") ? "portuguese" : tag.equals("nn-NO") ? "norwegian" : "english";
            assert DbpfLanguages.resolveSystem("system").equals(expected) : tag;
        }
        for (Spec.Distribution d : spec.distributions) {
            assert Renderers.rows(spec, d).size() == 4 : d.id;
            assert Renderers.rows(spec, d).get(1).id.equals("vulkan");
            assert Renderers.editionProblem(null, spec, d, "gles") == null;
            assert Renderers.editionProblem(null, spec, d, "vulkan") != null;
        }
        Map<String,String> report = Probe.parse("stock.status=missing\nstock.api=1.1.128\nstock.missing=robustness2,vulkan13\nturnip.status=crash\npanvk.status=error\npanvk.error=not installed\n");
        assert Renderers.judge(null, spec.mode("vulkan"), report).available : "Native Vulkan must not inherit DXVK requirements";
        spec.mode("vulkan").vulkanRequires.add("shaderInt16");
        Renderers.Status missingFeature = Renderers.judge(null, spec.mode("vulkan"), report);
        assert !missingFeature.available && missingFeature.reason.contains("shaderInt16");
        report.put("stock.shaderInt16", "1");
        assert Renderers.judge(null, spec.mode("vulkan"), report).available;
        spec.mode("vulkan").vulkanRequires.clear();
        for (String id : Arrays.asList("vulkan-turnip", "vulkan-panvk")) {
            Renderers.Status status = Renderers.judge(null, spec.mode(id), report);
            assert !status.available && status.reason != null && !status.reason.isEmpty();
        }
        Renderers.Status pending = new Renderers.Status(spec.mode("vulkan"), true, false, "not checked");
        assert !Renderers.checkedStatus(spec, pending, false).available;
        assert Renderers.checkedStatus(spec, pending, true).available;
        Renderers.Status failed = new Renderers.Status(spec.mode("vulkan"), false, false, "crashed");
        assert !Renderers.checkedStatus(spec, failed, true).available;
        List<Renderers.Status> statuses = Arrays.asList(new Renderers.Status(spec.mode("gles"),true,true,null),
            new Renderers.Status(spec.mode("vulkan"),false,false,"probe failed"));
        assert Renderers.effective("gles", statuses, "vulkan", true).equals("gles");
        for (String tag : Texts.LANGUAGES) {
            Locale.setDefault(Locale.forLanguageTag(tag)); Texts.reset();
            assert Texts.fmt(null, Texts.GAME_LANGUAGE_FALLBACK,"EDITION","REQUESTED","USED").contains("REQUESTED");
            assert !Texts.t(null, Texts.GAME_LANGUAGE_UNCHECKED).isEmpty();
            assert !Texts.t(null, Texts.R_EDITION_RENDERER).isEmpty();
        }
        for (int i = 0; i < args.length; i++) {
            byte[] data = Files.readAllBytes(Paths.get(args[i]));
            if (args[i].contains("malformed")) {
                try { DbpfLanguages.parse(data); throw new AssertionError("Malformed package accepted"); } catch (IOException expected) { }
            } else {
                List<String> langs = DbpfLanguages.parse(data);
                assert !langs.isEmpty() : args[i];
                if (args[i].contains("fixture")) assert langs.equals(Arrays.asList("english","german","russian")) : langs;
                System.out.println("PASS DBPF languages " + Paths.get(args[i]).getFileName() + ": " + langs);
            }
        }
        for (int launch = 0; launch < 30; launch++) {
            Set<String> fields = new HashSet<>();
            for (int edition = 0; edition < 4; edition++) {
                PlayParticles particles = new PlayParticles();
                assert fields.add(Arrays.toString(particles.x) + Arrays.toString(particles.phase));
                for (float x : particles.x) assert x >= .06f && x < .94f;
            }
        }
        System.out.println("PASS migration/idempotence/aliases, global language fallback, complete renderer rows and failed probes, 21 translations, randomized particles");
    }
}
