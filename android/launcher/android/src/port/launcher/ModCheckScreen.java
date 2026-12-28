package port.launcher;

import android.app.Dialog;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.File;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/** The full-screen mod-conflict report inside the launcher: a summary, one hint, groups by
 *  severity (duplicates and hidden pairs start folded) and one card per pair with its details.
 *  Cards are added in portions, so hundreds of pairs stay smooth. Back closes the report; a scan
 *  that is still running continues quietly in the background. */
final class ModCheckScreen {
    private static final int PORTION = 40, DETAIL_LIMIT = 40;
    private static final int GROUP_BAD = 100, GROUP_HIDDEN = 101;

    private final LauncherActivity activity;
    private final Ui ui;
    private final ModCheck check;
    private final android.os.Handler handler = new android.os.Handler(android.os.Looper.getMainLooper());
    private Dialog dialog;
    private ScrollView scroll;
    private LinearLayout content;
    private TextView progressLine;
    private TextView copiedNote;
    private int lastDone = -1, lastTotal = -1;
    private long lastStamp = -1;
    private boolean lastRunning;
    private final Map<Integer, Boolean> expanded = new HashMap<>();
    private final Set<String> openPairs = new LinkedHashSet<>();
    private final Map<Integer, Integer> portions = new HashMap<>();

    ModCheckScreen(LauncherActivity activity, Ui ui, ModCheck check) {
        this.activity = activity;
        this.ui = ui;
        this.check = check;
    }

    boolean showing() { return dialog != null && dialog.isShowing(); }

    void show() {
        if (showing()) return;
        Dialog made = new Dialog(activity, android.R.style.Theme_Material_NoActionBar);
        scroll = new ScrollView(activity);
        scroll.setFillViewport(true);
        scroll.setBackground(ui.backdrop());
        content = new LinearLayout(activity);
        content.setOrientation(LinearLayout.VERTICAL);
        int pad = ui.dp(16);
        content.setPadding(pad, pad, pad, pad + pad);
        scroll.addView(content, new ScrollView.LayoutParams(-1, -2));
        final int left = pad, top = pad, right = pad, bottom = pad + pad;
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            int[] edges = edges(insets);
            view.setPadding(left + edges[0], top + edges[1], right + edges[2], bottom + edges[3]);
            return insets;
        });
        scroll.requestApplyInsets();
        made.setContentView(scroll);
        if (made.getWindow() != null) made.getWindow().setLayout(-1, -1);
        made.setOnDismissListener(d -> { dialog = null; progressLine = null; handler.removeCallbacks(tick); });
        dialog = made;
        lastDone = -1; lastTotal = -1; lastRunning = check.running();
        lastStamp = check.stamp();
        made.show();
        build();
        handler.post(tick);
    }

    /** The screen rebuilds itself when a check starts or finishes (ModCheck.stamp changes, so a
     *  scan that starts and ends between two ticks is still caught); progress updates in place. */
    private final Runnable tick = new Runnable() {
        @Override public void run() {
            if (!showing()) return;
            boolean running = check.running();
            if (running && progressLine != null && (check.done() != lastDone || check.total() != lastTotal)) {
                lastDone = check.done(); lastTotal = check.total();
                progressLine.setText(ModCheckTexts.fmt(activity, ModCheckTexts.PROGRESS, lastDone, lastTotal));
            }
            long stamp = check.stamp();
            if (stamp != lastStamp) { lastStamp = stamp; rebuild(); }
            lastRunning = running;
            handler.postDelayed(this, 400);
        }
    };

    private void rebuild() {
        if (!showing()) return;
        int position = scroll.getScrollY();
        content.removeAllViews();
        progressLine = null;
        copiedNote = null;
        build();
        scroll.post(() -> { if (showing()) scroll.scrollTo(0, position); });
    }
    private void build() {
        content.addView(ui.heading(ModCheckTexts.t(activity, ModCheckTexts.TITLE)));
        summary();
        content.addView(ui.label(ModCheckTexts.t(activity, ModCheckTexts.HINT), 12, ui.muted));
        if (check.error() != null && !check.error().isEmpty())
            content.addView(ui.label(ModCheckTexts.fmt(activity, ModCheckTexts.ERROR, check.error()), 13, ui.error));
        ModConflicts.Report report = check.report();
        if (report != null) {
            List<ModConflicts.Pair> pairs = report.pairs;
            Set<String> ignored = check.ignored();
            List<ModConflicts.Pair> behaviour = new java.util.ArrayList<>(), cosmetic = new java.util.ArrayList<>(),
                duplicate = new java.util.ArrayList<>(), hidden = new java.util.ArrayList<>();
            for (ModConflicts.Pair pair : pairs) {
                if (ignored.contains(ModConflicts.pairKey(pair))) hidden.add(pair);
                else if (pair.severity >= ModConflicts.BEHAVIOUR) behaviour.add(pair);
                else if (pair.severity >= ModConflicts.COSMETIC) cosmetic.add(pair);
                else duplicate.add(pair);
            }
            group(ModCheckTexts.GROUP_BEHAVIOUR, ModConflicts.BEHAVIOUR, ui.error, behaviour, false);
            group(ModCheckTexts.GROUP_COSMETIC, ModConflicts.COSMETIC, Ui.WARNING, cosmetic, false);
            group(ModCheckTexts.GROUP_DUPLICATE, ModConflicts.DUPLICATE, ui.muted, duplicate, true);
            groupBad(report);
            groupHidden(hidden);
            shareCard();
        }
    }

    private void summary() {
        LinearLayout card = ui.card(content);
        if (check.running()) {
            progressLine = ui.label(ModCheckTexts.fmt(activity, ModCheckTexts.PROGRESS, check.done(), check.total()), 15, ui.text);
            progressLine.setTag("modprogress");
            card.addView(progressLine);
            final TextView[] cancelBox = new TextView[1];
            cancelBox[0] = ui.button(Texts.t(activity, Texts.CANCEL), Ui.SECONDARY,
                () -> { check.cancel(); Ui.enable(cancelBox[0], false); });
            card.addView(ui.buttons(cancelBox[0]));
            return;
        }
        if (check.noMods()) {
            card.addView(ui.label(ModCheckTexts.fmt(activity, ModCheckTexts.NO_MODS, path(check.downloads())), 14, ui.text));
            return;
        }
        ModConflicts.Report report = check.report();
        if (report == null) return;
        int problems = check.problemCount();
        String line = String.format(Locale.forLanguageTag(Texts.language(activity)),
            ModCheckTexts.pluralText(Texts.index(Texts.language(activity)), ModCheckTexts.MODS, report.packages), report.packages)
            + " · " + (problems > 0 ? ModCheckTexts.plural(activity, ModCheckTexts.CONFLICTS, problems)
                : ModCheckTexts.t(activity, ModCheckTexts.NO_CONFLICTS))
            + " · " + ModCheck.timeText(activity, report.finished);
        card.addView(ui.label(line, 14, problems > 0 ? Ui.WARNING : ui.text));
    }

    private void shareCard() {
        LinearLayout card = ui.card(content);
        TextView share = ui.button(ModCheckTexts.t(activity, ModCheckTexts.SHARE_REPORT), Ui.SECONDARY, this::shareReport);
        card.addView(ui.buttons(share));
        copiedNote = ui.label("", 13, ui.good);
        card.addView(copiedNote);
    }

    private void shareReport() {
        ModConflicts.Report report = check.report();
        if (report == null) return;
        // The launcher's reports reach the player through the clipboard; file names only.
        boolean copied = Diagnostics.copy(activity, ModConflicts.text(report, check.ignored()));
        if (copiedNote != null) copiedNote.setText(copied ? ModCheckTexts.t(activity, ModCheckTexts.COPIED) : Texts.t(activity, Texts.E_CLIPBOARD));
    }

    /* ------------------------------------------------------------- groups */

    private void group(int titleId, int severity, int colour, List<ModConflicts.Pair> pairs, boolean collapsed) {
        if (pairs.isEmpty()) return;
        LinearLayout body = fold(titleId, severity, colour, pairs.size(), collapsed);
        if (body == null) return;
        int shownCount = portion(severity);
        for (int i = 0; i < pairs.size() && i < shownCount; ++i) body.addView(pairCard(pairs.get(i), false));
        more(body, severity, pairs.size(), shownCount);
    }

    private void groupBad(ModConflicts.Report report) {
        if (report.bad.isEmpty()) return;
        LinearLayout body = fold(ModCheckTexts.GROUP_BAD, GROUP_BAD, ui.error, report.bad.size(), false);
        if (body == null) return;
        int shownCount = portion(GROUP_BAD);
        for (int i = 0; i < report.bad.size() && i < shownCount; ++i) body.addView(badCard(report.bad.get(i)));
        more(body, GROUP_BAD, report.bad.size(), shownCount);
    }

    private void groupHidden(List<ModConflicts.Pair> pairs) {
        if (pairs.isEmpty()) return;
        LinearLayout body = fold(ModCheckTexts.GROUP_HIDDEN, GROUP_HIDDEN, ui.muted, pairs.size(), true);
        if (body == null) return;
        int shownCount = portion(GROUP_HIDDEN);
        for (int i = 0; i < pairs.size() && i < shownCount; ++i) body.addView(pairCard(pairs.get(i), true));
        more(body, GROUP_HIDDEN, pairs.size(), shownCount);
    }

    /** The group's body, or null when it is folded; the heading's summary carries the count. */
    private LinearLayout fold(int titleId, int key, int colour, int count, boolean collapsed) {
        boolean open = expanded.containsKey(key) ? expanded.get(key) : !collapsed;
        View head = ui.foldHeading(ModCheckTexts.t(activity, titleId), Integer.toString(count), colour, open, on -> {
            expanded.put(key, on);
            rebuild();
        });
        head.setContentDescription(ModCheckTexts.t(activity, titleId) + ", " + count);
        content.addView(head);
        if (!open) return null;
        LinearLayout body = new LinearLayout(activity);
        body.setOrientation(LinearLayout.VERTICAL);
        content.addView(body, new LinearLayout.LayoutParams(-1, -2));
        return body;
    }

    private int portion(int key) {
        Integer shown = portions.get(key);
        return shown == null ? PORTION : shown;
    }

    private void more(LinearLayout body, int key, int count, int shownCount) {
        if (count <= shownCount) return;
        body.addView(ui.button(ModCheckTexts.fmt(activity, ModCheckTexts.SHOW_MORE, count - shownCount), Ui.QUIET,
            () -> { portions.put(key, shownCount + PORTION); rebuild(); }));
    }

    /* ------------------------------------------------------------- cards */

    private View pairCard(ModConflicts.Pair pair, boolean hiddenPair) {
        String key = ModConflicts.pairKey(pair);
        String a = leaf(pair.earlier), b = leaf(pair.later);
        String folderA = folder(pair.earlier), folderB = folder(pair.later);
        String sentence = pair.sameFile ? ModCheckTexts.t(activity, ModCheckTexts.PAIR_SAME)
            : ModCheckTexts.plural(activity, ModCheckTexts.PAIR,
                pair.total > 0 ? pair.total : pair.details.size());
        boolean open = openPairs.contains(key);
        LinearLayout card = ui.card(null);
        card.addView(ui.label(a, 15, ui.text));
        card.addView(ui.label(b, 15, ui.text));
        if (folderA.equals(folderB) && !folderA.isEmpty()) card.addView(ui.label(folderA, 12, ui.muted));
        else {
            if (!folderA.isEmpty()) card.addView(ui.label(folderA, 12, ui.muted));
            if (!folderB.isEmpty() && !folderB.equals(folderA)) card.addView(ui.label(folderB, 12, ui.muted));
        }
        TextView about = ui.label(sentence, 13, ui.muted);
        card.addView(about);
        if (open) details(card, pair);
        card.setFocusable(true);
        card.setClickable(true);
        card.setContentDescription(a + ", " + b + ", " + sentence);
        card.setOnClickListener(v -> {
            if (openPairs.contains(key)) openPairs.remove(key); else openPairs.add(key);
            rebuild();
        });
        if (hiddenPair) {
            card.addView(ui.buttons(ui.button(ModCheckTexts.t(activity, ModCheckTexts.UNHIDE), Ui.SECONDARY,
                () -> { check.setIgnored(key, false); rebuild(); })));
        } else {
            TextView hide = ui.button(ModCheckTexts.t(activity, ModCheckTexts.HIDE), Ui.SECONDARY,
                () -> { check.setIgnored(key, true); rebuild(); });
            TextView share = ui.button(ModCheckTexts.t(activity, ModCheckTexts.SHARE_REPORT), Ui.SECONDARY,
                () -> { if (Diagnostics.copy(activity, pairText(pair, sentence)) && copiedNote != null)
                    copiedNote.setText(ModCheckTexts.t(activity, ModCheckTexts.COPIED)); });
            card.addView(ui.buttons(hide, share));
        }
        return card;
    }

    private void details(LinearLayout card, ModConflicts.Pair pair) {
        int shown = Math.min(DETAIL_LIMIT, pair.details.size());
        for (int i = 0; i < shown; ++i) {
            ModConflicts.Detail detail = pair.details.get(i);
            String type = ModConflicts.typeName(detail.type);
            String kind = kind(detail.type, type);
            String name = detail.name == null || detail.name.isEmpty() ? type : detail.name;
            card.addView(ui.label(name.isEmpty() ? kind : kind + ": " + name, 13, ui.text));
            TextView tech = ui.label(ModCheckTexts.fmt(activity, ModCheckTexts.TECH, type,
                hex(detail.group), hex(detail.guid ? detail.guidValue : detail.instance)), 11, ui.muted);
            card.addView(tech);
        }
        if (pair.details.size() > shown)
            card.addView(ui.label(ModCheckTexts.fmt(activity, ModCheckTexts.SHOW_MORE, pair.details.size() - shown), 12, ui.muted));
    }

    private View badCard(ModConflicts.Bad bad) {
        LinearLayout card = ui.card(null);
        card.addView(ui.label(leaf(bad.file), 15, ui.text));
        String folder = folder(bad.file);
        if (!folder.isEmpty()) card.addView(ui.label(folder, 12, ui.muted));
        card.addView(ui.label(bad.reason == null ? "" : bad.reason, 12, ui.muted));
        return card;
    }

    /* ------------------------------------------------------------- helpers */

    /** The plain word for the common resource kinds; anything else keeps its technical name. */
    private String kind(int type, String typeText) {
        String[] words = ModCheckTexts.KIND_WORDS[Texts.index(Texts.language(activity))];
        switch (typeText) {
        case "BHAV": case "TREE": return words[0];
        case "OBJD": case "OBJf": case "GLOB": return words[1];
        case "TXTR": case "LIFO": case "IMG": return words[2];
        case "GMDC": case "CRES": case "SHPE": case "RCOL": return words[3];
        case "STR#": case "CTSS": case "TTAs": return words[4];
        case "LOT": return words[5];
        case "SIMP": return words[6];
        default: return typeText;
        }
    }

    private static String leaf(String relative) {
        int cut = relative.lastIndexOf('/');
        return cut < 0 ? relative : relative.substring(cut + 1);
    }

    private static String folder(String relative) {
        int cut = relative.lastIndexOf('/');
        return cut < 0 ? "" : relative.substring(0, cut);
    }

    private static String path(File folder) {
        return folder == null ? "" : folder.getAbsolutePath();
    }

    private static String hex(int value) {
        return String.format(Locale.ROOT, "%08x", value);
    }

    /** Names only: the shared text must not carry absolute paths with personal data. */
    private String pairText(ModConflicts.Pair pair, String sentence) {
        StringBuilder out = new StringBuilder(leaf(pair.earlier)).append(" <-> ").append(leaf(pair.later))
            .append("\n").append(sentence).append('\n');
        for (ModConflicts.Detail detail : pair.details) {
            String type = ModConflicts.typeName(detail.type);
            out.append("  ").append(kind(detail.type, type)).append(": ")
                .append(detail.name == null ? "" : detail.name).append(" (")
                .append(ModCheckTexts.fmt(activity, ModCheckTexts.TECH, type, hex(detail.group),
                    hex(detail.guid ? detail.guidValue : detail.instance))).append(")\n");
        }
        return out.toString();
    }

    private static int[] edges(android.view.WindowInsets insets) {
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            android.graphics.Insets e = insets.getInsets(
                android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.displayCutout());
            return new int[] {e.left, e.top, e.right, e.bottom};
        }
        return new int[] {insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
            insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom()};
    }
}
