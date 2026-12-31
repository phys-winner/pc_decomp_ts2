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
    static final String LEGACY="legacy", CASTAWAY="castaway",
            PETSTORIES="petstories", LIFESTORIES="lifestories";

    /** Edition-owned paths; these never point into another edition's saves. */
    static final class Edition {
        final String id, activity, library, dataPart, profilePrefix, product, executable, languageOption, runtimePrefix;
        Edition(String id,String activity,String library,String dataPart,String profilePrefix,String product,String executable,String languageOption,String runtimePrefix){
            this.id=id;this.activity=activity;this.library=library;this.dataPart=dataPart;this.profilePrefix=profilePrefix;
            this.product=product;this.executable=executable;this.languageOption=languageOption;this.runtimePrefix=runtimePrefix;
        }
        File profile(File base,String requested){
            if(requested!=null&&!requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}"))
                throw new IllegalArgumentException("Invalid QA profile name");
            return new File(base,profilePrefix+(requested==null?"userdata":requested));
        }
        String documents(){return "Documents/"+(LEGACY.equals(id)?"EA Games/":"Electronic Arts/")+product;}
        boolean stories(){return PETSTORIES.equals(id)||LIFESTORIES.equals(id);}
    }
    static Edition edition(String id){
        if(CASTAWAY.equals(id))return new Edition(id,"CastawayActivity","simscs","castaway","castaway-","The Sims Castaway Stories","SimsCS.exe","castaway_language","castaway");
        if(PETSTORIES.equals(id))return new Edition(id,"PetStoriesActivity","simsps","petstories","petstories-","The Sims Pet Stories","SimsPS.exe","petstories_language","petstories");
        if(LIFESTORIES.equals(id))return new Edition(id,"LifeStoriesActivity","simsls","lifestories","lifestories-","The Sims Life Stories","SimsLS.exe","lifestories_language","lifestories");
        if(!LEGACY.equals(id))throw new IllegalArgumentException("Unknown edition");
        return new Edition(id,"GameActivity","sims2","game","","The Sims 2 Legacy","Sims2EP9.exe","game_language","overlay");
    }

    /** All port-owned edition labels use the same edition metadata as its profile. */
    public static String editionName(String id) { return edition(id == null ? LEGACY : id).product; }
    static String loadingText(String template, String id) {
        return String.format(Locale.ROOT, template, editionName(id));
    }

    static final String NEIGHBORHOOD_BACKUPS = "neighborhood_backups";

    static boolean backUpNeighborhoods(String value) {
        return !"0".equals(value) && !"false".equals(value);
    }

    @Override public java.util.function.Consumer<android.app.AlertDialog> failureActions(android.app.Activity activity,String distribution,android.app.AlertDialog.Builder dialog){
        return LEGACY.equals(distribution)||CASTAWAY.equals(distribution)?NeighborhoodRecovery.addAction(activity,dialog):null;
    }

    /** Default profile log. A QA userdata extra overrides this through the launch "log" property. */
    @Override public String logFile(Context context, String distribution) {
        String folder = PETSTORIES.equals(distribution) ? "petstories-userdata" : LIFESTORIES.equals(distribution) ? "lifestories-userdata" : CASTAWAY.equals(distribution) ? "castaway-userdata" : "userdata";
        return new File(Environment.getExternalStorageDirectory(), "Sims2/" + folder + "/sims2.log").getAbsolutePath();
    }
    private static android.content.SharedPreferences controls;
    private static Context controlContext;
    static void initControls(Context context){
        controlContext=context;controls=context.getSharedPreferences("controls",Context.MODE_PRIVATE);
        NativeSettings.initialize(context);
    }
    /** Called once on the preparation worker, before either native engine starts. */
    static void prepareControls(Context context){
        org.sims2.port.launcher.ControlChoices.migrate(context,context.getSharedPreferences("controls",Context.MODE_PRIVATE));
    }
    private static boolean controlBoolean(String key,boolean fallback){
        return controlContext==null?fallback:"1".equals(org.sims2.port.launcher.ControlChoices.get(controlContext,key,fallback?"1":"0"));
    }
    private static boolean setControlBoolean(String key,boolean value){
        return controlContext!=null&&org.sims2.port.launcher.ControlChoices.put(controlContext,key,value?"1":"0");
    }
    static int uiScaleChoice(){
        try{return controlContext==null?0:Integer.parseInt(org.sims2.port.launcher.ControlChoices.get(controlContext,"requested_ui_scale","0"));}
        catch(NumberFormatException ignored){return 0;}
    }
    static boolean uiScaleChoice(int value){return controlContext!=null&&org.sims2.port.launcher.ControlChoices.put(controlContext,"requested_ui_scale",Integer.toString(Math.max(100,Math.min(300,value))));}
    static boolean uiSwipeControls(){return controlBoolean("ui_swipe_controls",true);}
    static boolean uiSwipeControls(boolean enabled){return setControlBoolean("ui_swipe_controls",enabled);}
    static boolean objectHeightButtons(){return controlBoolean("object_height_buttons",true);}
    static boolean objectHeightButtons(boolean enabled){return setControlBoolean("object_height_buttons",enabled);}
    static boolean showGameTools(){return controlBoolean("show_game_tools",false);}
    static boolean showGameTools(boolean enabled){return setControlBoolean("show_game_tools",enabled);}
    static boolean verboseLogging(){return controlContext!=null&&org.sims2.port.launcher.NativeChoices.read(controlContext,"verboseLogging")==1;}
    static boolean verboseLogging(boolean on){return controlContext!=null&&org.sims2.port.launcher.ControlChoices.policy(controlContext,"verboseLogging",on);}
    static boolean singleCore(){return controlContext!=null&&org.sims2.port.launcher.NativeChoices.read(controlContext,"singleCore")==1;}
    static boolean singleCore(boolean on){return controlContext!=null&&org.sims2.port.launcher.ControlChoices.policy(controlContext,"singleCore",on);}
    private static boolean hintShown(String key){return controls==null||org.sims2.port.launcher.ControlChoices.hint(controlContext,controls,key,false);}
    static boolean floorHintShown(){return hintShown("floor_swipe_hint_shown");}
    static void markFloorHintShown(){takeHint("floor_swipe_hint_shown");}
    static boolean takeCheatMenuHint(boolean qa){
        return takeHint(qa?"cheat_menu_hint_shown":"cheat_menu_hold_hint_shown");
    }
    static boolean takeTestingCheatsHint(boolean qa){
        return takeHint(qa?"qa_testing_cheats_hint_shown":"testing_cheats_hint_shown");
    }
    static boolean takeDecorationHint(boolean qa){
        String key=qa?"qa_decoration_hint_shown":"decoration_hint_shown";
        return !hintShown(key)&&takeHint(key);
    }
    private static boolean takeHint(String key){
        return controls!=null&&org.sims2.port.launcher.ControlChoices.hint(controlContext,controls,key,true);
    }
    static boolean timeHintShown(){return hintShown("time_swipe_hint_shown");}
    static void markTimeHintShown(){takeHint("time_swipe_hint_shown");}
    static boolean modsHintShown(){return hintShown("mods_layout_hint_shown");}
    static void markModsHintShown(){takeHint("mods_layout_hint_shown");}
    static android.content.SharedPreferences profileOptions(Context context, File profile) {
        return context.getSharedPreferences("port-" + profile.getName(), Context.MODE_PRIVATE);
    }

    static final int MIN_TARGET_RADIUS=4, MAX_TARGET_RADIUS=48;
    private static final int DEFAULT_TARGET_RADIUS=16;
    static int targetRadius(){
        int radius=DEFAULT_TARGET_RADIUS;
        try{if(controlContext!=null)radius=Integer.parseInt(org.sims2.port.launcher.ControlChoices.get(controlContext,"world_target_radius",Integer.toString(DEFAULT_TARGET_RADIUS)));}
        catch(NumberFormatException ignored){}
        return Math.max(MIN_TARGET_RADIUS,Math.min(MAX_TARGET_RADIUS,radius));
    }
    static boolean targetRadius(int radius){
        return controlContext!=null&&org.sims2.port.launcher.ControlChoices.put(controlContext,"world_target_radius",Integer.toString(Math.max(MIN_TARGET_RADIUS,Math.min(MAX_TARGET_RADIUS,radius))));
    }
    private static int cameraChoice(String key,int fallback,int low,int high){
        try{int value=controlContext==null?fallback:Integer.parseInt(org.sims2.port.launcher.ControlChoices.get(controlContext,key,Integer.toString(fallback)));
            return value>=low&&value<=high?value:fallback;
        }catch(NumberFormatException ignored){return fallback;}
    }
    static int cameraSensitivity(){return cameraChoice("camera_sensitivity",100,25,200);}
    static boolean cameraSensitivity(int value){return controlContext!=null&&value>=25&&value<=200&&org.sims2.port.launcher.ControlChoices.put(controlContext,"camera_sensitivity",Integer.toString(value));}
    static int cameraInertia(){return cameraChoice("camera_inertia",0,0,90);}
    static boolean cameraInertia(int value){return controlContext!=null&&value>=0&&value<=90&&org.sims2.port.launcher.ControlChoices.put(controlContext,"camera_inertia",Integer.toString(value));}
    static boolean targetRadiusHintShown(){return hintShown("world_target_radius_hint_shown");}
    static void markTargetRadiusHintShown(){takeHint("world_target_radius_hint_shown");}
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

    static String minimalGraphicsLabel(Context context) {
        return OFFER_TITLE[offerColumn(Launch.language(context))];
    }
    /** One offer policy; every edition uses the same original-options preset. */
    private static boolean wantsStartOffer(Context context, String distribution) {
        return isGameEdition(distribution) && !org.sims2.port.launcher.NativeChoices.minimalOfferAnswered(context) && wantsMinimalGraphicsOffer(android.os.Build.SUPPORTED_64_BIT_ABIS,
                launcherFlag(context, MINIMAL_GRAPHICS_ASKED).isFile());
    }
    private static boolean isGameEdition(String distribution) {
        return LEGACY.equals(distribution)||"castaway".equals(distribution)||"petstories".equals(distribution)||"lifestories".equals(distribution);
    }

    @Override public String[] startOffer(Context context, String distribution) {
        if (!wantsStartOffer(context, distribution)) return null;
        int column = offerColumn(Launch.language(context));
        return new String[] { OFFER_TITLE[column], OFFER_BODY[column], OFFER_ACCEPT[column], OFFER_DECLINE[column] };
    }

    @Override public boolean startOfferAnswer(Context context, String distribution, boolean accept) {
        if (!isGameEdition(distribution)) return true;
        if(!org.sims2.port.launcher.NativeChoices.minimalOffer(context,accept))return false;
        // Old flag consumers remain compatible; shared durable intent owns success.
        saveMinimalGraphicsAnswer(launcherFlag(context, MINIMAL_GRAPHICS_ASKED),
                launcherFlag(context, MINIMAL_GRAPHICS_ONCE), accept&&org.sims2.port.launcher.NativeChoices.read(context,"s2MinimalGraphics")==1);
        return true;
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

    /** Core startup inputs in all four supplied archives. Locale overrides, font names,
     * movies, Downloads and optional Legacy packs are deliberately not requirements.
     * Only metadata is read; modified contents and additional files are accepted. */
    static String[] requiredGameData(String distribution) {
        String[] core = {"TSData/Sys/default.ini", "TSData/Res/Config/globalProps.xml",
                "TSData/Res/Objects/objects.package", "TSData/Res/UI/ui.package",
                "TSData/Res/Text/UIText.package"};
        if (LEGACY.equals(distribution)) {
            // EP9 is the active engine/data set. Earlier Base Sys/Text/Objects inputs
            // are superseded; requiring them would reject working trimmed/modded data.
            String[] paths = new String[core.length + 2];
            for (int i = 0; i < core.length; ++i) paths[i] = "EP9/" + core[i];
            paths[core.length] = "Base/TSData/Res/UI/ui.package";
            paths[core.length + 1] = "Base/TSData/Res/UI/Fonts/FontStyle.ini";
            return paths;
        }
        if (CASTAWAY.equals(distribution)) {
            String[] paths = java.util.Arrays.copyOf(core, core.length + 2);
            paths[core.length] = "TSData/Res/Sound/Island.package";
            paths[core.length + 1] = "TSData/Res/UI/Fonts/FontStyle.ini";
            return paths;
        }
        if (PETSTORIES.equals(distribution) || LIFESTORIES.equals(distribution)) {
            String[] paths = java.util.Arrays.copyOf(core, core.length + 1);
            paths[core.length] = "TSData/Res/UI/Fonts/FontStyle.ini";
            return paths;
        }
        return new String[0];
    }

    static java.util.List<String> missingGameData(String distribution, File folder,
            java.util.Map<String,Long> mounted) {
        java.util.List<String> absent = new java.util.ArrayList<>();
        for (String path : requiredGameData(distribution)) {
            Long size = mounted == null ? null : mounted.get(path.toLowerCase(Locale.ROOT));
            if (size != null && size > 0) continue;
            File file = folder == null ? null : installationChild(folder, path);
            if (file == null || !file.isFile() || !file.canRead() || file.length() == 0) absent.add(path);
        }
        return absent;
    }

    @Override public java.util.List<String> missing(Context context, String distribution, String part, File folder) {
        return "game".equals(part) ? missingGameData(distribution, folder, null) : java.util.Collections.emptyList();
    }

    private static void requireGameData(Context context, String distribution, File folder,
            java.util.Map<String,Long> mounted) throws IOException {
        java.util.List<String> absent = missingGameData(distribution, folder, mounted);
        if (!absent.isEmpty()) throw new IOException(String.format(Locale.ROOT,
                context.getString(R.string.game_data_incomplete), String.join("\n", absent)));
    }

    /** Also used by direct activity starts, on the preparation worker before engine startup. */
    static void verifyStartup(Context context, Launch launch) throws IOException {
        requireGameData(context, launch.distribution(), launch.folder("game"), launch.mountedGameFiles("game"));
    }

    @Override public void verifyInstallation(Context context, String distribution, String part, File folder) throws IOException {
        if ("game".equals(part)) requireGameData(context, distribution, folder, null);
    }

    @Override public void verifyMount(Context context, String distribution, String part, File identity,
            java.util.Map<String,Long> sizes) throws IOException {
        if ("game".equals(part)) requireGameData(context, distribution, null, sizes);
        else verifyInstallation(context, distribution, part, identity);
    }

    @Override public void reconcileGameData(Context context, java.util.List<File> roots) {
        GalleryHygiene.runGameData(context, roots);
    }

    @Override public void migrate(Context context){
        org.sims2.port.launcher.OriginalTasteCompat.recoverPending(context);
        org.sims2.port.launcher.PortOptions.migrateUpscaler(context);
        if(context.getSharedPreferences("controls",Context.MODE_PRIVATE).getBoolean("show_fps",false))
            Launch.adopt(context,Collections.singletonMap("option.fps_counter","1"));
        // Adopt the old file before Launch atomically folds explicit edition choices into the global choice.
        String old=TouchLayer.readText(new File(Environment.getExternalStorageDirectory(),"Sims2/userdata/language.txt")).trim();
        for(String code:CODES)if(code.equals(old)){
            Launch.adopt(context,Collections.singletonMap("option.game_language",code));break;
        }
    }
    @Override public android.view.View optionEditor(Context context, String key){
        return "ts2_extender".equals(key) ? ExtenderSettings.button(context) : null;
    }
    @Override public String settingsSummary(Context context,String distribution){
        if(!PETSTORIES.equals(distribution)&&!LIFESTORIES.equals(distribution))return null;
        // The launcher has a language of its own, so the system's choice of resources does not fit.
        android.content.res.Configuration language=new android.content.res.Configuration(context.getResources().getConfiguration());
        language.setLocale(Locale.forLanguageTag(Launch.language(context)));
        return context.createConfigurationContext(language).getString(R.string.settings_edition_limits);
    }
    @Override public boolean optionResult(android.app.Activity activity, int request, int result, android.content.Intent data){
        return ExtenderSettings.importResult(activity, request, result, data);
    }
}
