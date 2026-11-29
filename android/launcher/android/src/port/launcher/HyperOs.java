package port.launcher;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Build;
import java.util.regex.Pattern;

/** The game-mode tip of the launcher (port.json "app.gameModeNotice", on by default; it began as
 *  the HyperOS tip, hence the name). Xiaomi's HyperOS, Samsung's One UI, the realme/OPPO/OnePlus
 *  systems, vivo's and HONOR's hold the processor and the GPU of an app that is not on their list
 *  of games at power-saving speeds, so a game stutters at any graphics settings until the player
 *  adds it to the system's game tool. The tip names only the tool of the device it runs on. It is
 *  offered once per launcher process, on a start from the icon (LauncherActivity), until the
 *  player chooses "Don't show again"; the launcher's About section turns it back on.
 *  Names: Game Turbo and Game Assistant (with its GT / Pro Gamer modes) were read from the
 *  resources of the apps on a HyperOS 3 and a realme UI 6 device; Gaming Hub / Game Booster,
 *  Ultra Game Mode and Game Manager come from the vendors' support pages. */
final class HyperOs {
    /** The Security app that carries Game Turbo (MIUISecurityCenter, also on HyperOS 2 and 3). */
    static final String SECURITY = "com.miui.securitycenter";
    /** Game Turbo's exported WelcomActivity, without a permission. */
    static final String GAME_TURBO = "com.miui.gamebooster.action.ACCESS_MAINACTIVITY";
    /** Its entry way "00009" makes WelcomActivity open the list for adding games itself
     *  (SelectGameActivity / SelectGameLandActivity). Its own action SELECT_GAME needs a
     *  signatureOrSystem permission and is not used. */
    static final String ENTRY = "track_gamebooster_enter_way", ADD_GAMES = "00009";
    /** Game Turbo's main screen, exported without a permission. */
    static final String GAME_TURBO_MAIN = "com.miui.gamebooster.ui.GameBoosterMainActivity";
    /** State.CHOICES: "1" after "Don't show again". */
    static final String NEVER = "hyperos.notice.never";
    /** Build.VERSION.INCREMENTAL of HyperOS: "OS3.0.3.0.WNLRUXM", "OS2.0.1.0.VNCCNXM"; MIUI's
     *  are "V14.0.5.0.TMRMIXM". */
    private static final Pattern VERSION = Pattern.compile("^OS\\d+\\.\\d+");
    /** Steps of open(): the add-games list, Game Turbo, its main screen, the Security app. */
    static final int STEPS = 4;

    /** Vendors with a game tool that the tip names; NONE: no tip on this device. */
    static final int NONE = 0, XIAOMI = 1, SAMSUNG = 2, OPLUS = 3, VIVO = 4, HONOR = 5;
    /** Samsung's Gaming Hub (Game Launcher before One UI 5.1) and the realme/OPPO/OnePlus Game
     *  Assistant; both are opened by their launch intents. */
    static final String GAMING_HUB = "com.samsung.android.game.gamehome", GAME_ASSISTANT = "com.oplus.games";
    /** Game Assistant's exported main screen (business.module.desktop.JumpSpaceActivity). Version
     *  10.38 let any app start it; 10.39.22 (realme UI 7) demands oppo.permission.OPPO_COMPONENT_SAFE,
     *  so open() skips it there (refusal) and starts the app's launch intent. */
    static final String GAME_ASSISTANT_MAIN = "com.oplus.games.action.desktop.space.main";

    private static boolean shown;

    private HyperOs() { }

    /** The vendor by public API only. Xiaomi counts with HyperOS (detected()); MIUI is left out as before. */
    static int vendor(String manufacturer, String incremental) {
        if (manufacturer == null) return NONE;
        String m = manufacturer.toLowerCase(java.util.Locale.ROOT);
        if (m.equals("xiaomi")) return detected(manufacturer, incremental) ? XIAOMI : NONE;
        if (m.equals("samsung")) return SAMSUNG;
        if (m.equals("realme") || m.equals("oppo") || m.equals("oneplus")) return OPLUS;
        if (m.equals("vivo") || m.equals("iqoo")) return VIVO;
        if (m.equals("honor")) return HONOR;
        return NONE;
    }

    static int vendor() { return vendor(Build.MANUFACTURER, Build.VERSION.INCREMENTAL); }

    /** The system's name for the title: "Smoother play on …". */
    static String system(int vendor, String manufacturer) {
        switch (vendor) {
        case XIAOMI: return "HyperOS";
        case SAMSUNG: return "One UI";
        case OPLUS: return "realme".equalsIgnoreCase(manufacturer) ? "realme UI" : "OnePlus".equalsIgnoreCase(manufacturer) ? "OxygenOS" : "ColorOS";
        case VIVO: return "iQOO".equalsIgnoreCase(manufacturer) ? "iQOO" : "vivo";
        case HONOR: return "MagicOS";
        default: return "";
        }
    }

    /** The tool the "Open …" button names; null: no known way in, and the tip has no such button. */
    static String tool(int vendor, int column) {
        switch (vendor) {
        case XIAOMI: return "Game Turbo";
        case SAMSUNG: return "Gaming Hub";
        case OPLUS: return pick(column, "Game Assistant", "Мастер игр", "Spielassistent", "Asystent gier",
            "Assistant de jeu", "Assistente giochi", "Asistente de juegos",
            "Spelassistent", "Peliavustaja", "Game-assistent",
            "Spilassistent", "Assistente de jogos", "Herní asistent",
            "ゲームアシスタント", "게임 어시스턴트", "游戏助手",
            "遊戲助理", "ผู้ช่วยเกม", "Spillassistent",
            "Assistente de jogos", "Játékasszisztens");
        default: return null;
        }
    }

    /** What the player does, in the launcher's language. Product names are the ones the device shows. */
    static String advice(int vendor, int column) {
        switch (vendor) {
        case XIAOMI: return pick(column,
            "add it to Game Turbo (Security app → Game Turbo → add game) and restart the game.",
            "добавьте её в Game Turbo (приложение «Безопасность» → Game Turbo → добавить игру) и перезапустите игру.",
            "fügen Sie es zu Game Turbo hinzu (App „Sicherheit“ → Game Turbo → Spiel hinzufügen) und starten Sie das Spiel neu.",
            "dodaj ją do Game Turbo (aplikacja „Bezpieczeństwo” → Game Turbo → dodaj grę) i uruchom grę ponownie.",
            "ajoutez le jeu à Game Turbo (application Sécurité → Game Turbo → Ajouter un jeu), puis relancez-le.",
            "aggiungi il gioco a Game Turbo (app Sicurezza → Game Turbo → Aggiungi gioco), quindi riavvialo.",
            "añade el juego a Game Turbo (app Seguridad → Game Turbo → Añadir juego) y reinícialo.",
            "lägg till spelet i Game Turbo (appen Säkerhet → Game Turbo → Lägg till spel) och starta om spelet.",
            "lisää peli Game Turboon (Suojaus-sovellus → Game Turbo → Lisää peli) ja käynnistä peli uudelleen.",
            "voeg de game toe aan Game Turbo (app Beveiliging → Game Turbo → Game toevoegen) en start de game opnieuw.",
            "føj spillet til Game Turbo (appen Sikkerhed → Game Turbo → Tilføj spil), og genstart spillet.",
            "adicione o jogo ao Game Turbo (app Segurança → Game Turbo → Adicionar jogo) e reinicie o jogo.",
            "přidejte hru do Game Turbo (aplikace Zabezpečení → Game Turbo → Přidat hru) a spusťte ji znovu.",
            "Game Turboにゲームを追加し（セキュリティアプリ → Game Turbo → ゲームを追加）、ゲームを再起動してください。",
            "Game Turbo에 게임을 추가한 뒤(보안 앱 → Game Turbo → 게임 추가) 게임을 다시 시작하세요.",
            "将游戏添加到 Game Turbo（手机管家 → Game Turbo → 添加游戏），然后重启游戏。",
            "將遊戲加入 Game Turbo（安全中心 → Game Turbo → 新增遊戲），然後重新啟動遊戲。",
            "เพิ่มเกมใน Game Turbo (แอปความปลอดภัย → Game Turbo → เพิ่มเกม) แล้วเริ่มเกมใหม่",
            "legg til spillet i Game Turbo (appen Sikkerhet → Game Turbo → Legg til spill) og start spillet på nytt.",
            "adicione o jogo ao Game Turbo (aplicação Segurança → Game Turbo → Adicionar jogo) e reinicie o jogo.",
            "add hozzá a játékot a Game Turbo szolgáltatáshoz (Biztonság alkalmazás → Game Turbo → Játék hozzáadása), majd indítsd újra a játékot.");
        case SAMSUNG: return pick(column,
            "add it to Gaming Hub (Gaming Hub → ⋮ → add games), select the performance profile in Game Booster and restart the game.",
            "добавьте её в Gaming Hub (Gaming Hub → ⋮ → добавить игры), выберите в Game Booster профиль производительности и перезапустите игру.",
            "fügen Sie es zu Gaming Hub hinzu (Gaming Hub → ⋮ → Spiele hinzufügen), wählen Sie in Game Booster das Leistungsprofil und starten Sie das Spiel neu.",
            "dodaj ją do Gaming Hub (Gaming Hub → ⋮ → dodaj gry), wybierz w Game Booster profil wydajności i uruchom grę ponownie.",
            "ajoutez le jeu à Gaming Hub (Gaming Hub → ⋮ → Ajouter des jeux), sélectionnez le profil de performances dans Game Booster, puis relancez le jeu.",
            "aggiungi il gioco a Gaming Hub (Gaming Hub → ⋮ → Aggiungi giochi), seleziona il profilo prestazioni in Game Booster e riavvia il gioco.",
            "añade el juego a Gaming Hub (Gaming Hub → ⋮ → Añadir juegos), selecciona el perfil de rendimiento en Game Booster y reinicia el juego.",
            "lägg till spelet i Gaming Hub (Gaming Hub → ⋮ → Lägg till spel), välj prestandaprofilen i Game Booster och starta om spelet.",
            "lisää peli Gaming Hubiin (Gaming Hub → ⋮ → Lisää pelejä), valitse suorituskykyprofiili Game Boosterissa ja käynnistä peli uudelleen.",
            "voeg de game toe aan Gaming Hub (Gaming Hub → ⋮ → Games toevoegen), kies het prestatieprofiel in Game Booster en start de game opnieuw.",
            "føj spillet til Gaming Hub (Gaming Hub → ⋮ → Tilføj spil), vælg ydelsesprofilen i Game Booster, og genstart spillet.",
            "adicione o jogo ao Gaming Hub (Gaming Hub → ⋮ → Adicionar jogos), selecione o perfil de desempenho no Game Booster e reinicie o jogo.",
            "přidejte hru do Gaming Hubu (Gaming Hub → ⋮ → Přidat hry), v Game Boosteru vyberte profil výkonu a spusťte hru znovu.",
            "Gaming Hubにゲームを追加し（Gaming Hub → ⋮ → ゲームを追加）、Game Boosterでパフォーマンスプロファイルを選んでゲームを再起動してください。",
            "Gaming Hub에 게임을 추가하고(Gaming Hub → ⋮ → 게임 추가), Game Booster에서 성능 프로필을 선택한 뒤 게임을 다시 시작하세요.",
            "将游戏添加到 Gaming Hub（Gaming Hub → ⋮ → 添加游戏），在 Game Booster 中选择性能配置，然后重启游戏。",
            "將遊戲加入 Gaming Hub（Gaming Hub → ⋮ → 新增遊戲），在 Game Booster 中選取效能設定，再重新啟動遊戲。",
            "เพิ่มเกมใน Gaming Hub (Gaming Hub → ⋮ → เพิ่มเกม) เลือกโปรไฟล์ประสิทธิภาพใน Game Booster แล้วเริ่มเกมใหม่",
            "legg til spillet i Gaming Hub (Gaming Hub → ⋮ → Legg til spill), velg ytelsesprofilen i Game Booster og start spillet på nytt.",
            "adicione o jogo ao Gaming Hub (Gaming Hub → ⋮ → Adicionar jogos), selecione o perfil de desempenho no Game Booster e reinicie o jogo.",
            "add hozzá a játékot a Gaming Hubhoz (Gaming Hub → ⋮ → Játékok hozzáadása), válaszd ki a teljesítményprofilt a Game Boosterben, majd indítsd újra a játékot.");
        case OPLUS: return pick(column,
            "add it to Game Assistant (Game Assistant → Add games), turn on GT mode or Pro Gamer mode there and restart the game.",
            "добавьте её в «Мастер игр» («Мастер игр» → «Добавить игры»), включите там «Режим GT» или «игровой режим Pro» и перезапустите игру.",
            "fügen Sie es zum Spielassistenten hinzu (Spielassistent → „Spiele hinzufügen“), schalten Sie dort den GT-Modus oder den Pro Gamer-Modus ein und starten Sie das Spiel neu.",
            "dodaj ją do Asystenta gier (Asystent gier → „Dodaj gry”), włącz tam Tryb GT lub Tryb Pro Gamer i uruchom grę ponownie.",
            "ajoutez le jeu à l’Assistant de jeu (Assistant de jeu → Ajouter des jeux), activez le mode GT ou Pro Gamer, puis relancez le jeu.",
            "aggiungi il gioco all’Assistente giochi (Assistente giochi → Aggiungi giochi), attiva la modalità GT o Pro Gamer e riavvia il gioco.",
            "añade el juego al Asistente de juegos (Asistente de juegos → Añadir juegos), activa el modo GT o Pro Gamer y reinicia el juego.",
            "lägg till spelet i Spelassistent (Spelassistent → Lägg till spel), aktivera GT-läget eller Pro Gamer-läget och starta om spelet.",
            "lisää peli Peliavustajaan (Peliavustaja → Lisää pelejä), ota GT-tila tai Pro Gamer -tila käyttöön ja käynnistä peli uudelleen.",
            "voeg de game toe aan de Game-assistent (Game-assistent → Games toevoegen), schakel de GT-modus of Pro Gamer-modus in en start de game opnieuw.",
            "føj spillet til Spilassistent (Spilassistent → Tilføj spil), slå GT-tilstand eller Pro Gamer-tilstand til, og genstart spillet.",
            "adicione o jogo ao Assistente de jogos (Assistente de jogos → Adicionar jogos), ative o modo GT ou Pro Gamer e reinicie o jogo.",
            "přidejte hru do Herního asistenta (Herní asistent → Přidat hry), zapněte režim GT nebo Pro Gamer a spusťte hru znovu.",
            "ゲームアシスタントにゲームを追加し（ゲームアシスタント → ゲームを追加）、GTモードまたはPro Gamerモードを有効にしてゲームを再起動してください。",
            "게임 어시스턴트에 게임을 추가하고(게임 어시스턴트 → 게임 추가), GT 모드 또는 Pro Gamer 모드를 켠 뒤 게임을 다시 시작하세요.",
            "将游戏添加到游戏助手（游戏助手 → 添加游戏），开启 GT 模式或 Pro Gamer 模式，然后重启游戏。",
            "將遊戲加入遊戲助理（遊戲助理 → 新增遊戲），開啟 GT 模式或 Pro Gamer 模式，再重新啟動遊戲。",
            "เพิ่มเกมในผู้ช่วยเกม (ผู้ช่วยเกม → เพิ่มเกม) เปิดโหมด GT หรือโหมด Pro Gamer แล้วเริ่มเกมใหม่",
            "legg til spillet i Spillassistent (Spillassistent → Legg til spill), slå på GT-modus eller Pro Gamer-modus og start spillet på nytt.",
            "adicione o jogo ao Assistente de jogos (Assistente de jogos → Adicionar jogos), ative o modo GT ou Pro Gamer e reinicie o jogo.",
            "add hozzá a játékot a Játékasszisztenshez (Játékasszisztens → Játékok hozzáadása), kapcsold be a GT vagy a Pro Gamer módot, majd indítsd újra a játékot.");
        case VIVO: return pick(column,
            "add it to Ultra Game Mode (Settings → Ultra Game Mode → add game) and restart the game.",
            "добавьте её в Ultra Game Mode (Настройки → Ultra Game Mode → добавить игру) и перезапустите игру.",
            "fügen Sie es zum Ultra Game Mode hinzu (Einstellungen → Ultra Game Mode → Spiel hinzufügen) und starten Sie das Spiel neu.",
            "dodaj ją do Ultra Game Mode (Ustawienia → Ultra Game Mode → dodaj grę) i uruchom grę ponownie.",
            "ajoutez le jeu à Ultra Game Mode (Paramètres → Ultra Game Mode → Ajouter un jeu), puis relancez-le.",
            "aggiungi il gioco a Ultra Game Mode (Impostazioni → Ultra Game Mode → Aggiungi gioco), quindi riavvialo.",
            "añade el juego a Ultra Game Mode (Ajustes → Ultra Game Mode → Añadir juego) y reinícialo.",
            "lägg till spelet i Ultra Game Mode (Inställningar → Ultra Game Mode → Lägg till spel) och starta om spelet.",
            "lisää peli Ultra Game Modeen (Asetukset → Ultra Game Mode → Lisää peli) ja käynnistä peli uudelleen.",
            "voeg de game toe aan Ultra Game Mode (Instellingen → Ultra Game Mode → Game toevoegen) en start de game opnieuw.",
            "føj spillet til Ultra Game Mode (Indstillinger → Ultra Game Mode → Tilføj spil), og genstart spillet.",
            "adicione o jogo ao Ultra Game Mode (Configurações → Ultra Game Mode → Adicionar jogo) e reinicie o jogo.",
            "přidejte hru do Ultra Game Mode (Nastavení → Ultra Game Mode → Přidat hru) a spusťte ji znovu.",
            "Ultra Game Modeにゲームを追加し（設定 → Ultra Game Mode → ゲームを追加）、ゲームを再起動してください。",
            "Ultra Game Mode에 게임을 추가한 뒤(설정 → Ultra Game Mode → 게임 추가) 게임을 다시 시작하세요.",
            "将游戏添加到 Ultra Game Mode（设置 → Ultra Game Mode → 添加游戏），然后重启游戏。",
            "將遊戲加入 Ultra Game Mode（設定 → Ultra Game Mode → 新增遊戲），然後重新啟動遊戲。",
            "เพิ่มเกมใน Ultra Game Mode (การตั้งค่า → Ultra Game Mode → เพิ่มเกม) แล้วเริ่มเกมใหม่",
            "legg til spillet i Ultra Game Mode (Innstillinger → Ultra Game Mode → Legg til spill) og start spillet på nytt.",
            "adicione o jogo ao Ultra Game Mode (Definições → Ultra Game Mode → Adicionar jogo) e reinicie o jogo.",
            "add hozzá a játékot az Ultra Game Mode-hoz (Beállítások → Ultra Game Mode → Játék hozzáadása), majd indítsd újra a játékot.");
        case HONOR: return pick(column,
            "add it to Game Manager (Settings → Apps → Game Manager → Add games) and restart the game.",
            "добавьте её в Game Manager (Настройки → Приложения → Game Manager → добавить игры) и перезапустите игру.",
            "fügen Sie es zum Game Manager hinzu (Einstellungen → Apps → Game Manager → Spiele hinzufügen) und starten Sie das Spiel neu.",
            "dodaj ją do Game Manager (Ustawienia → Aplikacje → Game Manager → dodaj gry) i uruchom grę ponownie.",
            "ajoutez le jeu à Game Manager (Paramètres → Applications → Game Manager → Ajouter des jeux), puis relancez-le.",
            "aggiungi il gioco a Game Manager (Impostazioni → App → Game Manager → Aggiungi giochi), quindi riavvialo.",
            "añade el juego a Game Manager (Ajustes → Aplicaciones → Game Manager → Añadir juegos) y reinícialo.",
            "lägg till spelet i Game Manager (Inställningar → Appar → Game Manager → Lägg till spel) och starta om spelet.",
            "lisää peli Game Manageriin (Asetukset → Sovellukset → Game Manager → Lisää pelejä) ja käynnistä peli uudelleen.",
            "voeg de game toe aan Game Manager (Instellingen → Apps → Game Manager → Games toevoegen) en start de game opnieuw.",
            "føj spillet til Game Manager (Indstillinger → Apps → Game Manager → Tilføj spil), og genstart spillet.",
            "adicione o jogo ao Game Manager (Configurações → Apps → Game Manager → Adicionar jogos) e reinicie o jogo.",
            "přidejte hru do Game Manageru (Nastavení → Aplikace → Game Manager → Přidat hry) a spusťte ji znovu.",
            "Game Managerにゲームを追加し（設定 → アプリ → Game Manager → ゲームを追加）、ゲームを再起動してください。",
            "Game Manager에 게임을 추가한 뒤(설정 → 앱 → Game Manager → 게임 추가) 게임을 다시 시작하세요.",
            "将游戏添加到 Game Manager（设置 → 应用 → Game Manager → 添加游戏），然后重启游戏。",
            "將遊戲加入 Game Manager（設定 → 應用程式 → Game Manager → 新增遊戲），然後重新啟動遊戲。",
            "เพิ่มเกมใน Game Manager (การตั้งค่า → แอป → Game Manager → เพิ่มเกม) แล้วเริ่มเกมใหม่",
            "legg til spillet i Game Manager (Innstillinger → Apper → Game Manager → Legg til spill) og start spillet på nytt.",
            "adicione o jogo ao Game Manager (Definições → Aplicações → Game Manager → Adicionar jogos) e reinicie o jogo.",
            "add hozzá a játékot a Game Managerhez (Beállítások → Alkalmazások → Game Manager → Játékok hozzáadása), majd indítsd újra a játékot.");
        default: return "";
        }
    }

    private static String pick(int column, String... texts) { return texts[column >= 0 && column < texts.length ? column : 0]; }

    /** HyperOS by public API only: Xiaomi as the manufacturer (any case) and an OS version. */
    static boolean detected(String manufacturer, String incremental) {
        return "Xiaomi".equalsIgnoreCase(manufacturer) && incremental != null && VERSION.matcher(incremental).find();
    }

    static boolean detected() { return detected(Build.MANUFACTURER, Build.VERSION.INCREMENTAL); }

    /** The tip is still to be offered in this process: the port asks for it, the device runs
     *  HyperOS and the player has not turned it off. */
    static boolean due(Context context, Spec spec) {
        return spec.hyperosNotice && !shown && vendor() != NONE && !never(context);
    }

    /** The tip was offered: not again in this process. */
    static void shown() { shown = true; }

    static boolean never(Context context) { return "1".equals(State.get(context, State.CHOICES, NEVER, "0")); }

    static void never(Context context, boolean never) { State.put(context, State.CHOICES, NEVER, never ? "1" : null); }

    /** Opens the device's game tool, trying its ways in (way()) in order; false when none could
     *  start. The tool may still close at once by its own rules (turned off, not set up yet):
     *  nothing tells that apart, so the tip's text says where the tool is. */
    static boolean open(Activity activity) {
        int vendor = vendor();
        String tool = tool(vendor, 0);
        for (int step = 0; step < STEPS; ++step) {
            Intent intent = way(activity, vendor, step);
            if (intent == null) continue;
            String refusal = refusal(activity, intent);
            if (refusal != null) {
                android.util.Log.w("Launcher", tool + ", step " + (step + 1) + " skipped: " + refusal);
                continue;
            }
            try {
                activity.startActivity(intent);
                return true;
            } catch (ActivityNotFoundException | SecurityException e) {
                android.util.Log.w("Launcher", tool + ", step " + (step + 1) + ": " + e);
            }
        }
        return false;
    }

    /** The intent of a step of open() for this vendor; null when the step has nothing to start.
     *  Xiaomi: every step (intent()). Game Assistant: its exported desktop action (its launcher
     *  icon is hidden until the player turns it on), then its launch intent. Gaming Hub: the
     *  launch intent. Built only when the step is reached: a launch intent needs package visibility. */
    static Intent way(Context context, int vendor, int step) {
        switch (vendor) {
        case XIAOMI: return intent(context, step);
        case SAMSUNG: return step == STEPS - 1 ? context.getPackageManager().getLaunchIntentForPackage(GAMING_HUB) : null;
        case OPLUS: return step == STEPS - 2 ? new Intent(GAME_ASSISTANT_MAIN).setPackage(GAME_ASSISTANT).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            : step == STEPS - 1 ? context.getPackageManager().getLaunchIntentForPackage(GAME_ASSISTANT) : null;
        default: return null;
        }
    }

    /** Why the activity a way in resolves to is known to refuse this app, or null: it is not
     *  exported, or it demands a permission the app does not hold. A way that does not resolve is
     *  still tried (an implicit intent starts without package visibility), so only a certain
     *  refusal skips it. */
    static String refusal(Context context, Intent intent) {
        ResolveInfo info = context.getPackageManager().resolveActivity(intent, 0);
        ActivityInfo activity = info == null ? null : info.activityInfo;
        if (activity == null) return null;
        if (!activity.exported) return activity.name + " is not exported";
        if (activity.permission != null && context.checkSelfPermission(activity.permission) != PackageManager.PERMISSION_GRANTED)
            return activity.name + " requires " + activity.permission;
        return null;
    }

    /** A step's intent; null when the step has nothing to start. In Game Turbo's own task (its
     *  activities have a task affinity of their own), so "back" returns to the launcher. The
     *  implicit intents need no package visibility; the Security app's launch intent does
     *  (the manifest's queries name com.miui.securitycenter when "hyperosNotice" is set). */
    static Intent intent(Context context, int step) {
        switch (step) {
        case 0: return new Intent(GAME_TURBO).setPackage(SECURITY).putExtra(ENTRY, ADD_GAMES).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        case 1: return new Intent(GAME_TURBO).setPackage(SECURITY).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        case 2: return new Intent().setClassName(SECURITY, GAME_TURBO_MAIN).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        default: return context.getPackageManager().getLaunchIntentForPackage(SECURITY);
        }
    }
}
