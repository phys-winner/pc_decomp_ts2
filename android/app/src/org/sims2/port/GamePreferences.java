package org.sims2.port;

import android.content.Context;
import android.os.Environment;
import org.sims2.port.launcher.Launch;
import org.sims2.port.launcher.PortHooks;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.Collections;
import java.util.Locale;

/** Shared controls and launcher choices; old Legacy language selections migrate once. */
public final class GamePreferences implements PortHooks {
    static final String LEGACY="legacy", CASTAWAY="castaway";

    static final String NEIGHBORHOOD_BACKUPS = "neighborhood_backups";

    static boolean backUpNeighborhoods(String value) {
        return !"0".equals(value) && !"false".equals(value);
    }

    @Override public java.util.function.Consumer<android.app.AlertDialog> failureActions(android.app.Activity activity,String distribution,android.app.AlertDialog.Builder dialog){
        return LEGACY.equals(distribution)||CASTAWAY.equals(distribution)?NeighborhoodRecovery.addAction(activity,dialog):null;
    }

    /** Default profile log. A QA userdata extra overrides this through the launch "log" property. */
    @Override public String logFile(Context context, String distribution) {
        String folder = CASTAWAY.equals(distribution) ? "castaway-userdata" : "userdata";
        return new File(Environment.getExternalStorageDirectory(), "Sims2/" + folder + "/sims2.log").getAbsolutePath();
    }
    private static android.content.SharedPreferences controls;
    static void initControls(Context context){controls=context.getSharedPreferences("controls",Context.MODE_PRIVATE);}
    static boolean uiSwipeControls(){return controls==null||controls.getBoolean("ui_swipe_controls",true);}
    static void uiSwipeControls(boolean enabled){if(controls!=null)controls.edit().putBoolean("ui_swipe_controls",enabled).apply();}
    static boolean objectHeightButtons(){return controls==null||controls.getBoolean("object_height_buttons",true);}
    static void objectHeightButtons(boolean enabled){if(controls!=null)controls.edit().putBoolean("object_height_buttons",enabled).apply();}
    static boolean showGameTools(){return controls!=null&&controls.getBoolean("show_game_tools",false);}
    static void showGameTools(boolean enabled){if(controls!=null)controls.edit().putBoolean("show_game_tools",enabled).apply();}
    static boolean floorHintShown(){return controls==null||controls.getBoolean("floor_swipe_hint_shown",false);}
    static void markFloorHintShown(){if(controls!=null)controls.edit().putBoolean("floor_swipe_hint_shown",true).apply();}
    static boolean takeCheatMenuHint(boolean qa){
        return takeHint(qa?"cheat_menu_hint_shown":"cheat_menu_hold_hint_shown");
    }
    static boolean takeTestingCheatsHint(boolean qa){
        return takeHint(qa?"qa_testing_cheats_hint_shown":"testing_cheats_hint_shown");
    }
    private static boolean takeHint(String key){
        if(controls==null||controls.getBoolean(key,false))return false;
        controls.edit().putBoolean(key,true).apply();
        return true;
    }
    static boolean timeHintShown(){return controls==null||controls.getBoolean("time_swipe_hint_shown",false);}
    static void markTimeHintShown(){if(controls!=null)controls.edit().putBoolean("time_swipe_hint_shown",true).apply();}
    static boolean modsHintShown(){return controls==null||controls.getBoolean("mods_layout_hint_shown",false);}
    static void markModsHintShown(){if(controls!=null)controls.edit().putBoolean("mods_layout_hint_shown",true).apply();}
    static android.content.SharedPreferences profileOptions(Context context, File profile) {
        return context.getSharedPreferences("port-" + profile.getName(), Context.MODE_PRIVATE);
    }

    static final int MIN_TARGET_RADIUS=4, MAX_TARGET_RADIUS=48;
    private static final int DEFAULT_TARGET_RADIUS=16;
    static int targetRadius(){
        int radius=controls==null?DEFAULT_TARGET_RADIUS:controls.getInt("world_target_radius",DEFAULT_TARGET_RADIUS);
        return Math.max(MIN_TARGET_RADIUS,Math.min(MAX_TARGET_RADIUS,radius));
    }
    static void targetRadius(int radius){
        if(controls!=null)controls.edit().putInt("world_target_radius",radius).apply();
    }
    static boolean targetRadiusHintShown(){return controls==null||controls.getBoolean("world_target_radius_hint_shown",false);}
    static void markTargetRadiusHintShown(){if(controls!=null)controls.edit().putBoolean("world_target_radius_hint_shown",true).apply();}
    static final String[] CODES={"english","french","german","italian","spanish","swedish","finnish","dutch","danish","brazilian","czech","japanese","koreana","russian","schinese","tchinese","polish","thai","norwegian","portuguese","hungarian"};
    static Locale gameLocale(String selection,Locale system){
        if("system".equals(selection))selection=systemLanguage(system);
        String[] tags={"en","fr","de","it","es","sv","fi","nl","da","pt-BR","cs","ja","ko","ru","zh-Hans","zh-Hant","pl","th","nb","pt-PT","hu"};
        int[] ids={1,2,3,4,5,6,7,8,9,10,11,14,15,16,17,18,20,21,22,23,25};
        for(int i=0;i<CODES.length;i++)if(CODES[i].equalsIgnoreCase(selection)||Integer.toString(ids[i]).equals(selection))return Locale.forLanguageTag(tags[i]);
        return Locale.ENGLISH;
    }
    static String systemLanguage(Locale locale){
        String[] languages={"en","fr","de","it","es","sv","fi","nl","da","pt","cs","ja","ko","ru","zh","zh","pl","th","no","pt","hu"};
        if("pt".equals(locale.getLanguage()))return "BR".equals(locale.getCountry())?"brazilian":"portuguese";
        if("zh".equals(locale.getLanguage()))return "Hant".equals(locale.getScript())||"TW".equals(locale.getCountry())||"HK".equals(locale.getCountry())||"MO".equals(locale.getCountry())?"tchinese":"schinese";
        if("nb".equals(locale.getLanguage())||"nn".equals(locale.getLanguage()))return "norwegian";
        for(int i=0;i<languages.length;i++)if(languages[i].equals(locale.getLanguage()))return CODES[i];
        return "english";
    }
    /** files/launcher flag: the first-start question has been answered. */
    static final String MINIMAL_GRAPHICS_ASKED = "minimal-graphics.asked";
    /** files/launcher flag: turn the preset on once, then the game deletes it. */
    static final String MINIMAL_GRAPHICS_ONCE = "minimal-graphics.once";
    private static final String[] OFFER_TITLE = {
        "Minimal graphics", "Минимальная графика", "Minimale Grafik", "Minimalna grafika",
        "Graphismes minimaux", "Grafica minima", "Gráficos mínimos",
        "Minimal grafik", "Minimigrafiikka", "Minimale graphics",
        "Minimal grafik", "Gráficos mínimos", "Minimální grafika",
        "最低グラフィック設定", "최소 그래픽 설정", "最低画质",
        "最低畫質", "กราฟิกขั้นต่ำ", "Minimal grafikk",
        "Gráficos mínimos", "Minimális grafika"};
    private static final String[] OFFER_BODY = {
        "This device cannot run the 64-bit game library. Minimal graphics uses less memory and runs better on a weak device. You can change this later in the game's graphics options.",
        "Это устройство не поддерживает 64-битную библиотеку игры. Минимальная графика снижает потребление памяти и повышает производительность на слабом устройстве. Позже это можно изменить в графических настройках игры.",
        "Dieses Gerät kann die 64-Bit-Bibliothek des Spiels nicht ausführen. Minimale Grafik braucht weniger Speicher und läuft auf einem schwachen Gerät besser. Später lässt sich das in den Grafikeinstellungen des Spiels ändern.",
        "To urządzenie nie obsługuje 64-bitowej biblioteki gry. Minimalna grafika zużywa mniej pamięci i działa lepiej na słabym urządzeniu. Później można to zmienić w ustawieniach grafiki gry.",
        "Cet appareil ne peut pas exécuter la bibliothèque 64 bits du jeu. Les graphismes minimaux consomment moins de mémoire et améliorent les performances sur un appareil peu puissant. Vous pourrez modifier ce réglage dans les options graphiques du jeu.",
        "Questo dispositivo non può eseguire la libreria a 64 bit del gioco. La grafica minima usa meno memoria e migliora le prestazioni sui dispositivi meno potenti. Puoi modificare questa impostazione in seguito nelle opzioni grafiche del gioco.",
        "Este dispositivo no puede ejecutar la biblioteca de 64 bits del juego. Los gráficos mínimos consumen menos memoria y mejoran el rendimiento en dispositivos poco potentes. Puedes cambiar este ajuste más adelante en las opciones gráficas del juego.",
        "Den här enheten kan inte köra spelets 64-bitarsbibliotek. Minimal grafik använder mindre minne och fungerar bättre på en svagare enhet. Du kan ändra detta senare i spelets grafikinställningar.",
        "Tämä laite ei voi käyttää pelin 64-bittistä kirjastoa. Minimigrafiikka käyttää vähemmän muistia ja toimii paremmin hitaammalla laitteella. Voit muuttaa asetusta myöhemmin pelin grafiikka-asetuksissa.",
        "Dit apparaat kan de 64-bits bibliotheek van de game niet uitvoeren. Minimale graphics gebruiken minder geheugen en werken beter op een minder krachtig apparaat. Je kunt dit later wijzigen in de grafische instellingen van de game.",
        "Denne enhed kan ikke køre spillets 64-bit-bibliotek. Minimal grafik bruger mindre hukommelse og kører bedre på en mindre kraftig enhed. Du kan ændre dette senere i spillets grafikindstillinger.",
        "Este dispositivo não consegue executar a biblioteca de 64 bits do jogo. Os gráficos mínimos usam menos memória e melhoram o desempenho em aparelhos menos potentes. Você pode mudar essa opção mais tarde nas configurações gráficas do jogo.",
        "Toto zařízení nemůže spustit 64bitovou knihovnu hry. Minimální grafika šetří paměť a na slabším zařízení běží lépe. Tuto volbu můžete později změnit v nastavení grafiky ve hře.",
        "この端末ではゲームの64ビットライブラリを実行できません。グラフィック設定を最低にするとメモリ使用量が減り、性能の低い端末でも快適に動作します。 この設定は後でゲーム内のグラフィックオプションから変更できます。",
        "이 기기에서는 게임의 64비트 라이브러리를 실행할 수 없습니다. 최소 그래픽 설정은 메모리 사용량을 줄여 성능이 낮은 기기에서 게임을 더 원활하게 실행합니다. 나중에 게임의 그래픽 옵션에서 이 설정을 변경할 수 있습니다.",
        "此设备无法运行游戏的 64 位库。最低画质可减少内存用量，使游戏在性能较低的设备上运行得更流畅。 稍后可在游戏的图形选项中更改此设置。",
        "這部裝置無法執行遊戲的 64 位元程式庫。最低畫質可減少記憶體用量，讓遊戲在效能較低的裝置上執行得更流暢。 稍後可在遊戲的圖形選項中變更此設定。",
        "อุปกรณ์นี้ไม่สามารถเรียกใช้ไลบรารีเกม 64 บิตได้ กราฟิกขั้นต่ำใช้หน่วยความจำน้อยลงและช่วยให้เกมทำงานได้ดีขึ้นบนอุปกรณ์ที่มีประสิทธิภาพต่ำ คุณสามารถเปลี่ยนค่านี้ภายหลังได้ในตัวเลือกกราฟิกของเกม",
        "Denne enheten kan ikke kjøre spillets 64-bitersbibliotek. Minimal grafikk bruker mindre minne og fungerer bedre på en svakere enhet. Du kan endre dette senere i spillets grafikkinnstillinger.",
        "Este dispositivo não consegue executar a biblioteca de 64 bits do jogo. Os gráficos mínimos consomem menos memória e melhoram o desempenho em dispositivos menos potentes. Pode alterar esta definição mais tarde nas opções gráficas do jogo.",
        "Ez az eszköz nem tudja futtatni a játék 64 bites programkönyvtárát. A minimális grafika kevesebb memóriát használ, és gyengébb eszközön jobb teljesítményt nyújt. Ezt később a játék grafikai beállításaiban módosíthatod."};
    private static final String[] OFFER_ACCEPT = {"Turn on", "Включить", "Aktivieren", "Włącz",
        "Activer", "Attiva", "Activar",
        "Aktivera", "Ota käyttöön", "Inschakelen",
        "Slå til", "Ativar", "Zapnout",
        "有効にする", "켜기", "启用",
        "開啟", "เปิดใช้", "Slå på",
        "Ativar", "Bekapcsolás"};
    private static final String[] OFFER_DECLINE = {"Not now", "Не сейчас", "Nicht jetzt", "Nie teraz",
        "Pas maintenant", "Non ora", "Ahora no",
        "Inte nu", "Ei nyt", "Niet nu",
        "Ikke nu", "Agora não", "Teď ne",
        "今はしない", "나중에", "暂不",
        "暫時不要", "ไว้ทีหลัง", "Ikke nå",
        "Agora não", "Most nem"};
    private static final String[] ETC2_TITLE = {
        "32-bit device", "32-битное устройство", "32-Bit-Gerät", "Urządzenie 32-bitowe",
        "Appareil 32 bits", "Dispositivo a 32 bit", "Dispositivo de 32 bits",
        "32-bitarsenhet", "32-bittinen laite", "32-bits apparaat",
        "32-bit-enhed", "Dispositivo de 32 bits", "32bitové zařízení",
        "32ビット端末", "32비트 기기", "32 位设备",
        "32 位元裝置", "อุปกรณ์ 32 บิต", "32-biters enhet",
        "Dispositivo de 32 bits", "32 bites eszköz"};
    private static final String[] ETC2_BODY = {
        "This device cannot run the 64-bit game library. Minimal graphics uses less memory and runs better on a weak device. Converting textures to ETC2 also uses less memory when the graphics chip supports it. You can change graphics later in the game, and convert textures from this screen.",
        "Это устройство не поддерживает 64-битную библиотеку игры. Минимальная графика снижает потребление памяти и повышает производительность на слабом устройстве. Конвертация текстур в ETC2 тоже снижает потребление памяти, если видеочип её поддерживает. Графику позже можно изменить в игре, а текстуры — на этом экране.",
        "Dieses Gerät kann die 64-Bit-Bibliothek des Spiels nicht ausführen. Minimale Grafik braucht weniger Speicher und läuft auf einem schwachen Gerät besser. Texturen in ETC2 umzuwandeln spart ebenfalls Speicher, wenn der Grafikchip das Format unterstützt. Die Grafik lässt sich später im Spiel ändern, die Texturen auf diesem Bildschirm.",
        "To urządzenie nie obsługuje 64-bitowej biblioteki gry. Minimalna grafika zużywa mniej pamięci i działa lepiej na słabym urządzeniu. Konwersja tekstur do ETC2 też zużywa mniej pamięci, jeśli układ graficzny obsługuje ten format. Grafikę można później zmienić w grze, a tekstury na tym ekranie.",
        "Cet appareil ne peut pas exécuter la bibliothèque 64 bits du jeu. Les graphismes minimaux consomment moins de mémoire et améliorent les performances sur un appareil peu puissant. La conversion des textures au format ETC2 réduit aussi l’utilisation de la mémoire si la puce graphique prend ce format en charge. Vous pourrez modifier les graphismes dans le jeu et convertir les textures depuis cet écran.",
        "Questo dispositivo non può eseguire la libreria a 64 bit del gioco. La grafica minima usa meno memoria e migliora le prestazioni sui dispositivi meno potenti. Convertire le texture in ETC2 riduce ulteriormente l’uso della memoria se il chip grafico supporta il formato. Puoi modificare la grafica nel gioco e convertire le texture da questa schermata.",
        "Este dispositivo no puede ejecutar la biblioteca de 64 bits del juego. Los gráficos mínimos consumen menos memoria y mejoran el rendimiento en dispositivos poco potentes. Convertir las texturas a ETC2 también reduce el uso de memoria si el chip gráfico admite ese formato. Puedes cambiar los gráficos en el juego y convertir las texturas desde esta pantalla.",
        "Den här enheten kan inte köra spelets 64-bitarsbibliotek. Minimal grafik använder mindre minne och fungerar bättre på en svagare enhet. Om grafikchippet stöder ETC2 sparar det också minne att konvertera texturer till det formatet. Du kan ändra grafiken i spelet och konvertera texturer från den här skärmen.",
        "Tämä laite ei voi käyttää pelin 64-bittistä kirjastoa. Minimigrafiikka käyttää vähemmän muistia ja toimii paremmin hitaammalla laitteella. Tekstuurien muuntaminen ETC2-muotoon säästää myös muistia, jos grafiikkapiiri tukee sitä. Voit muuttaa grafiikka-asetuksia pelissä ja muuntaa tekstuurit tässä näkymässä.",
        "Dit apparaat kan de 64-bits bibliotheek van de game niet uitvoeren. Minimale graphics gebruiken minder geheugen en werken beter op een minder krachtig apparaat. Texturen naar ETC2 converteren bespaart ook geheugen als de grafische chip dit formaat ondersteunt. Je kunt de graphics in de game aanpassen en de texturen vanaf dit scherm converteren.",
        "Denne enhed kan ikke køre spillets 64-bit-bibliotek. Minimal grafik bruger mindre hukommelse og kører bedre på en mindre kraftig enhed. Konvertering af teksturer til ETC2 sparer også hukommelse, hvis grafikchippen understøtter formatet. Du kan ændre grafikken i spillet og konvertere teksturer fra denne skærm.",
        "Este dispositivo não consegue executar a biblioteca de 64 bits do jogo. Os gráficos mínimos usam menos memória e melhoram o desempenho em aparelhos menos potentes. Converter as texturas para ETC2 também economiza memória se o chip gráfico oferecer suporte ao formato. Você pode ajustar os gráficos no jogo e converter as texturas nesta tela.",
        "Toto zařízení nemůže spustit 64bitovou knihovnu hry. Minimální grafika šetří paměť a na slabším zařízení běží lépe. Převod textur do formátu ETC2 také šetří paměť, pokud ho grafický čip podporuje. Grafiku můžete upravit ve hře a textury převést na této obrazovce.",
        "この端末ではゲームの64ビットライブラリを実行できません。グラフィック設定を最低にするとメモリ使用量が減り、性能の低い端末でも快適に動作します。 グラフィックスチップが対応している場合は、テクスチャをETC2に変換することでもメモリ使用量を減らせます。グラフィック設定は後でゲーム内から変更でき、テクスチャはこの画面から変換できます。",
        "이 기기에서는 게임의 64비트 라이브러리를 실행할 수 없습니다. 최소 그래픽 설정은 메모리 사용량을 줄여 성능이 낮은 기기에서 게임을 더 원활하게 실행합니다. 그래픽 칩이 ETC2를 지원하면 텍스처를 ETC2로 변환해 메모리 사용량을 더 줄일 수 있습니다. 그래픽 설정은 게임에서 바꿀 수 있고 텍스처는 이 화면에서 변환할 수 있습니다.",
        "此设备无法运行游戏的 64 位库。最低画质可减少内存用量，使游戏在性能较低的设备上运行得更流畅。 如果图形芯片支持 ETC2，将纹理转换为此格式也能节省内存。可在游戏中调整画质，也可在此界面转换纹理。",
        "這部裝置無法執行遊戲的 64 位元程式庫。最低畫質可減少記憶體用量，讓遊戲在效能較低的裝置上執行得更流暢。 如果圖形晶片支援 ETC2，將材質轉換成這個格式也可節省記憶體。可在遊戲中調整畫質，也可在此畫面轉換材質。",
        "อุปกรณ์นี้ไม่สามารถเรียกใช้ไลบรารีเกม 64 บิตได้ กราฟิกขั้นต่ำใช้หน่วยความจำน้อยลงและช่วยให้เกมทำงานได้ดีขึ้นบนอุปกรณ์ที่มีประสิทธิภาพต่ำ การแปลงพื้นผิวเป็น ETC2 ยังช่วยประหยัดหน่วยความจำหากชิปกราฟิกรองรับ คุณสามารถปรับกราฟิกได้ในเกมและแปลงพื้นผิวได้จากหน้าจอนี้",
        "Denne enheten kan ikke kjøre spillets 64-bitersbibliotek. Minimal grafikk bruker mindre minne og fungerer bedre på en svakere enhet. Å konvertere teksturer til ETC2 sparer også minne hvis grafikkbrikken støtter formatet. Du kan endre grafikken i spillet og konvertere teksturer fra denne skjermen.",
        "Este dispositivo não consegue executar a biblioteca de 64 bits do jogo. Os gráficos mínimos consomem menos memória e melhoram o desempenho em dispositivos menos potentes. Converter as texturas para ETC2 também poupa memória se o processador gráfico suportar o formato. Pode alterar os gráficos no jogo e converter as texturas a partir deste ecrã.",
        "Ez az eszköz nem tudja futtatni a játék 64 bites programkönyvtárát. A minimális grafika kevesebb memóriát használ, és gyengébb eszközön jobb teljesítményt nyújt. A textúrák ETC2 formátumba alakítása is memóriát takarít meg, ha a grafikus chip támogatja a formátumot. A grafikát később a játékban állíthatod be, a textúrákat pedig ezen a képernyőn alakíthatod át."};
    private static final String[] ETC2_CONTINUE = {"Continue", "Продолжить", "Weiter", "Kontynuuj",
        "Continuer", "Continua", "Continuar",
        "Fortsätt", "Jatka", "Doorgaan",
        "Fortsæt", "Continuar", "Pokračovat",
        "続ける", "계속", "继续",
        "繼續", "ดำเนินการต่อ", "Fortsett",
        "Continuar", "Folytatás"};
    private static final String[] ETC2_TEXTURES = {
        "Convert textures to ETC2",
        "Конвертировать текстуры в ETC2",
        "Texturen nach ETC2 umwandeln",
        "Konwertuj tekstury do ETC2",
        "Convertir les textures en ETC2", "Converti le texture in ETC2", "Convertir las texturas a ETC2",
        "Konvertera texturer till ETC2", "Muunna tekstuurit ETC2-muotoon", "Texturen naar ETC2 converteren",
        "Konvertér teksturer til ETC2", "Converter as texturas para ETC2", "Převést textury do ETC2",
        "テクスチャをETC2に変換", "텍스처를 ETC2로 변환", "将纹理转换为 ETC2",
        "將材質轉換成 ETC2", "แปลงพื้นผิวเป็น ETC2", "Konverter teksturer til ETC2",
        "Converter as texturas para ETC2", "Textúrák átalakítása ETC2 formátumba"};

    /** True when the device has no arm64-v8a and the question has not been answered. */
    static boolean wantsMinimalGraphicsOffer(String[] abis, boolean asked) {
        if (asked) return false;
        if (abis != null) for (String abi : abis) if ("arm64-v8a".equals(abi)) return false;
        return true;
    }

    /** The graphics question may also offer ETC2. nativeBcUnsupported is true only when DXT/BC
     *  is known to be missing. A missing scan is not alreadyConverted. */
    static boolean wantsEtc2Offer(boolean graphicsOffer, boolean probed, boolean etc2,
            boolean nativeBcUnsupported, boolean alreadyConverted, boolean converterPresent) {
        return graphicsOffer && probed && etc2 && nativeBcUnsupported && !alreadyConverted && converterPresent;
    }

    static File launcherFlag(Context context, String name) {
        File dir = new File(context.getFilesDir(), "launcher");
        if (!dir.isDirectory()) dir.mkdirs();
        return new File(dir, name);
    }

    /** The profile already has the preset's snapshot: drop the one-shot and do not ask native again. */
    static boolean armMinimalGraphics(File once, File backup) {
        if (backup.isFile()) {
            if (once.isFile()) once.delete();
            return false;
        }
        return once.isFile();
    }

    static boolean saveMinimalGraphicsAnswer(File asked, File once, boolean enable) {
        if (enable) {
            if (!once.isFile() && !writeFlag(once)) return false;
        } else if (once.isFile() && !once.delete()) {
            return false;
        }
        return asked.isFile() || writeFlag(asked);
    }

    private static boolean writeFlag(File file) {
        if (file.isFile()) return true;
        File dir = file.getParentFile();
        if (dir != null && !dir.isDirectory() && !dir.mkdirs()) return false;
        File part = new File(file.getPath() + ".tmp");
        try (FileOutputStream out = new FileOutputStream(part)) {
            out.write('1');
            out.getFD().sync();
        } catch (IOException e) {
            part.delete();
            return false;
        }
        if (!part.renameTo(file)) {
            part.delete();
            return file.isFile();
        }
        return true;
    }

    // The prompt tables follow the launcher language column order.
    private static int offerColumn(String language) {
        switch (language) {
        case "ru": return 1;
        case "de": return 2;
        case "pl": return 3;
        case "fr": return 4;
        case "it": return 5;
        case "es": return 6;
        case "sv": return 7;
        case "fi": return 8;
        case "nl": return 9;
        case "da": return 10;
        case "pt-BR": return 11;
        case "cs": return 12;
        case "ja": return 13;
        case "ko": return 14;
        case "zh-Hans": return 15;
        case "zh-Hant": return 16;
        case "th": return 17;
        case "nb": return 18;
        case "pt-PT": return 19;
        case "hu": return 20;
        default: return 0;
        }
    }

    /** Castaway does not implement the native graphics preset yet. */
    private static boolean wantsStartOffer(Context context, String distribution) {
        return LEGACY.equals(distribution) && wantsMinimalGraphicsOffer(android.os.Build.SUPPORTED_64_BIT_ABIS,
                launcherFlag(context, MINIMAL_GRAPHICS_ASKED).isFile());
    }

    @Override public String[] startOffer(Context context, String distribution) {
        if (!wantsStartOffer(context, distribution)) return null;
        int column = offerColumn(Launch.language(context));
        return new String[] { OFFER_TITLE[column], OFFER_BODY[column], OFFER_ACCEPT[column], OFFER_DECLINE[column] };
    }

    @Override public boolean startOfferAnswer(Context context, String distribution, boolean accept) {
        if (!LEGACY.equals(distribution)) return true;
        return saveMinimalGraphicsAnswer(launcherFlag(context, MINIMAL_GRAPHICS_ASKED),
                launcherFlag(context, MINIMAL_GRAPHICS_ONCE), accept);
    }

    @Override public boolean offerEtc2(Context context, String distribution, boolean probed, boolean etc2,
            boolean nativeBcUnsupported, boolean alreadyConverted, boolean converterPresent) {
        return wantsEtc2Offer(wantsStartOffer(context, distribution),
            probed, etc2, nativeBcUnsupported, alreadyConverted, converterPresent);
    }

    @Override public String[] startOfferEtc2(Context context, String distribution) {
        if (!wantsStartOffer(context, distribution)) return null;
        int column = offerColumn(Launch.language(context));
        return new String[] { ETC2_TITLE[column], ETC2_BODY[column], ETC2_CONTINUE[column],
            OFFER_TITLE[column], ETC2_TEXTURES[column] };
    }

    /** Installation identity is shared by folder adoption, ZIP staging and readiness. */
    private static File installationChild(File root, String path) {
        File at = root;
        for (String name : path.split("/")) {
            if (at == null) return null;
            File direct = new File(at, name);
            if (direct.exists()) { at = direct; continue; }
            File[] files = at.listFiles();
            at = null;
            if (files != null) for (File file : files) if (name.equalsIgnoreCase(file.getName())) { at = file; break; }
        }
        return at;
    }

    @Override public java.util.List<String> missing(Context context, String distribution, String part, File folder) {
        java.util.List<String> absent = new java.util.ArrayList<>();
        if (!"game".equals(part)) return absent;
        String[] required = LEGACY.equals(distribution)
            ? new String[] {"Base/TSData/", "EP9/TSData/", "EP9/TSData/Res/Config/globalProps.xml"}
            : CASTAWAY.equals(distribution)
                ? new String[] {"TSData/Res/Config/globalProps.xml", "TSData/Res/Sound/Island.package"}
                : new String[0];
        for (String path : required) {
            File file = installationChild(folder, path);
            if (file == null || (path.endsWith("/") ? !file.isDirectory() || !file.canRead()
                    : !file.isFile() || !file.canRead() || file.length() == 0)) absent.add(path);
        }
        return absent;
    }

    @Override public void verifyInstallation(Context context, String distribution, String part, File folder) throws IOException {
        java.util.List<String> absent = missing(context, distribution, part, folder);
        if (!absent.isEmpty()) throw new IOException(distribution + ": " + String.join(", ", absent));
    }

    @Override public void migrate(Context context){
        org.sims2.port.launcher.PortOptions.migrateUpscaler(context);
        if(context.getSharedPreferences("controls",Context.MODE_PRIVATE).getBoolean("show_fps",false))
            Launch.adopt(context,Collections.singletonMap("option.fps_counter","1"));
        // Even when the launcher migrates globally, option.game_language belongs only to Legacy.
        if(context.getClass().getName().equals("org.sims2.port.CastawayActivity"))return;
        String old=TouchLayer.readText(new File(Environment.getExternalStorageDirectory(),"Sims2/userdata/language.txt")).trim();
        for(String code:CODES)if(code.equals(old)){
            Launch.adopt(context,Collections.singletonMap("option.game_language",code));break;
        }
    }
    @Override public android.view.View optionEditor(Context context, String key){
        return "ts2_extender".equals(key) ? ExtenderSettings.button(context) : null;
    }
    @Override public boolean optionResult(android.app.Activity activity, int request, int result, android.content.Intent data){
        return ExtenderSettings.importResult(activity, request, result, data);
    }
}
