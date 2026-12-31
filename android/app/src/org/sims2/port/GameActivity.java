package org.sims2.port;

import android.app.Activity;
import org.sims2.port.launcher.FpsOverlay;
import org.sims2.port.launcher.Launch;
import org.sims2.port.launcher.NeighborhoodBackup;
import org.sims2.port.launcher.SaveImport;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Environment;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.FrameLayout;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.Button;
import android.widget.CheckBox;
import android.content.Context;
import android.text.InputFilter;
import android.text.InputType;
import android.view.inputmethod.InputMethodManager;
import android.view.inputmethod.EditorInfo;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/** Original game UI fills the surface. Android dialogs edit only settings and native text. */
public class GameActivity extends Activity implements SurfaceHolder.Callback {
    private volatile java.util.List<NeighborhoodBackup.Manifest> neighborhoodGenerations = java.util.Collections.emptyList();
    private volatile NeighborhoodBackup neighborhoodSession;

    private native boolean nativeStart(String game,String data,String images,String args,boolean verbose);
    private static native void nativeSurface(Object surface);
    static native void nativeKey(int vk,boolean down);
    static native void nativeMouseButton(int button,boolean down);
    static native void nativeMouseMove(float x,float y,boolean relative);
    static native void nativeMouseWarp(float x,float y);
    static native void nativeMouseWheel(int delta);
    private static native void nativePreviewContact(boolean active);
    static native int nativeTouchContext();
    private static native int nativeUiLayoutSet();
    static native boolean nativeTouchRewards();
    private static native boolean nativeTouchPhoto();
    static native int nativeTouchHitKind(float x,float y);
    static native boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected);
    static native void nativeCsCancelPoint();
    static native int nativeCsDragBegin(int key,float x,float y,long epoch);
    static native void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy);
    static native float[] nativeTouchUiPick(float x,float y,float diameter);
    static native long nativeTouchSwipeFeedback();
    static native boolean nativeTouchFloorButtonUsed();
    static native WorldTarget[] nativeTouchTargets(float x,float y,int radius);
    static native boolean nativeTouchConfirmTarget(int x,int y,long key);
    static native long nativeTouchToolToken();
    static native long nativeTouchCursor();
    static native int nativeTouchObjectCost();
    static native boolean nativeTouchObjectPreview(long token);
    private static native long nativeFrameTimes(int[] intervalsUs);
    static native String nativeGpuStrings();
    static native int nativeFpsLimit();
    private static native void nativeDisplayMode(int mode,float hz,int fps,int divisor);
    static native String nativeNeighborhoodFailure();
    static native int nativeRendererActive();
    private static native long nativeCheatsRequest(String command);
    private static native long nativeCheatsStatus(int serial);
    private static native String[] nativeCheatsRows(int serial);
    private static native void nativeCheatsCancel();
    static native boolean nativeTestingCheats();
    private static native void nativeTestingCheatsShift(boolean on);
    static native long nativeTouchGameSize();
    static native long nativeTouchLayoutEpoch();
    static native long nativeTouchRotateObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction);
    static native long nativeTouchRotateObjectStatus(int serial);
    static native boolean nativeTouchObjectHeightCapable(long token);
    static native long nativeTouchHeightObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction);
    static native int nativeTouchFillKind();
    static native int nativeBuildToolMode();
    static native int nativeDecorationToken();
    static native int nativeRemoveDecoration(int token,float x,float y,long gameSize,long layoutEpoch,int probe);
    static native int nativeDecorationResult(int serial);
    static native boolean nativeTouchTooltip(float x,float y,boolean hold);
    static native long nativeTouchFillRoom(float x,float y,long tool,int context,long gameSize,long layoutEpoch);
    static native long nativeTouchFillRoomStatus(int serial);
    static native int nativeTouchUiScale();
    static native boolean nativeTouchSetUiScale(int percent);
    static native boolean nativeTouchPanCas(float normalizedDy);
    static native boolean nativeTouchCamera(float normalizedDx,float normalizedDy,float radians,float zoom,float pitch);
    static native boolean nativeTouchPan(float fromX,float fromY,float toX,float toY);
    static native void nativeTouchCameraContact(boolean active);
    static native boolean nativeTouchScroll(float x,float y,int amount,int context,long gameSize,long layoutEpoch);
    static native long nativeTouchScrollOwner();
    static native void nativeTouchStopFling();
    static native boolean nativeTouchFling(float x,float y,int amount,int context,long gameSize,long layoutEpoch,long owner);
    static native boolean nativeTouchCatalogInfo(float x,float y,int context,long gameSize,long layoutEpoch);
    static native boolean nativeTouchClearCatalog();
    static native boolean nativeTouchToolMenu(int action,int context,long gameSize,long layoutEpoch);
    static native byte[] nativeTouchReadText(float x,float y);
    static native int nativeTextLimit();
    static native long nativeTouchReplaceText(byte[] utf8);
    static native long nativeTouchReplaceTextStatus(int serial);
    static native void nativeTouchCancelText();
    private static native void nativePause(boolean paused);
    private static native void nativeLowMemory();
    private static native boolean nativeNeighborhoodBackground();
    private static native boolean nativeNeighborhoodActive(boolean interaction);
    private static native boolean nativeNeighborhoodInput(String source);
    private String neighborhoodFrameworkEvent="outside input dispatch";
    private String neighborhoodLastIgnoredEvent="";
    private File base;
    private File galleryProfile;
    private Launch launch;
    private Context strings;
    private FrameLayout root;
    private boolean firstFrame;
    private static native long nativeHudState();
    private static native void nativeRenderer(int mode,String libraries,String cache);
    // engineOwner reserves preparation. Only a successful nativeStart owns gameplay JNI.
    private boolean started, resumed;
    private volatile boolean startupCancelled;
    private Thread backupWorker; // Only while inside the interruptible mirror, guarded by this.
    private TouchLayer touch;
    private GamepadLayer gamepad;
    private float preferredRefreshRate;
    private SurfaceView graphicsView;
    private static GameActivity active;
    // Retained across activity destruction: the native engine and its JNI owner live until process exit.
    private static GameActivity engineOwner;
    private GameActivity retryAfterCleanup; // UI thread only, before Launch.attach or profile access.

    private boolean returnToEngineOwner() {
        GameActivity owner = engineOwner;
        if (owner == null || owner == this) return false;
        if (!owner.started && owner.startupCancelled) {
            if (owner.retryAfterCleanup != null && !owner.retryAfterCleanup.isDestroyed())
                owner.retryAfterCleanup.finish();
            owner.retryAfterCleanup = this;
            return true;
        }
        boolean resumed = !owner.isDestroyed() && !owner.isFinishing()
            && Launch.moveGameTaskToFront(this, owner.getClass().getName(), owner.getTaskId());
        if (!resumed) Launch.openLauncher(this, distributionId());
        finish();
        return true;
    }

    private void releaseStartup() {
        if (engineOwner != this) return;
        engineOwner = null;
        GameActivity retry = retryAfterCleanup;
        retryAfterCleanup = null;
        if (retry != null && !retry.startupCancelled && !retry.isFinishing() && !retry.isDestroyed())
            retry.recreate();
    }

    private void checkPreparation() throws java.io.InterruptedIOException {
        if (startupCancelled) throw new java.io.InterruptedIOException("Engine startup cancelled");
    }

    private AlertDialog settingsDialog,textDialog,cheatDialog;
    private WorldTargetMenu targetMenu;
    private int cheatSerial;
    private boolean cheatCatalogRequest;
    private int cheatMenuContext;
    private long cheatMenuSize,cheatMenuEpoch;
    private java.util.List<CheatCommands.Command> cheats;
    private LinearLayout loadingView;
    private TextView objectCost;
    private LinearLayout objectControls,heightControls;
    private Button raiseButton,lowerButton;
    private Runnable heightRepeat;
    private LinearLayout photoControls;
    private Button rotateButton,rotateLeftButton,placeButton,cancelButton,helpButton,toolsButton;
    private BuildButtons buildButtons;
    private CheckBox testingCheats;
    private FpsOverlay fpsOverlay;
    private String fpsMode;
    private FrameLayout targetRadiusPanel;
    private LinearLayout targetRadiusTextPanel;
    private TextView targetRadiusHint;
    private FrameLayout toolMenu;
    private int toolMenuContext;
    private long toolMenuSize,toolMenuEpoch;
    private int safeLeft,safeTop,safeRight,safeBottom;
    private EditText textEditor;
    private TextView scaleStatus;
    private int textSerial,desiredScale,lastSubmittedScale;
    private SeekBar scaleControl;
    private boolean scaleRequested;
    private String textDraft="";
    private final android.os.Handler controlHandler=new android.os.Handler(android.os.Looper.getMainLooper());
    private final Runnable updateControls=new Runnable(){public void run(){
        if(active!=GameActivity.this||!started||touch==null)return;
        long hud=nativeHudState();
        if(!firstFrame&&(hud&0x80000000L)!=0){
            firstFrame=true;root.removeView(loadingView);loadingView=null;launch.firstFrame(root);updateFpsOverlay();
            scheduleQaCrash();
        }
        touch.syncContext(nativeTouchContext());touch.syncToolToken(nativeTouchToolToken());
        touch.pollCommands();
        applyDisplayRate(nativeFpsLimit());
        if(toolMenu!=null&&!toolMenuValid())closeToolMenu();
        if(targetMenu!=null&&!targetMenu.isCurrent())closeTargetMenu();
        refreshObjectControls();
        showDamagedPackages();
        showModsHint();
        showTimeHint();
        showFloorHint();
        showDecorationHint();
        if(textSerial!=0)handleTextReceipt(nativeTouchReplaceTextStatus(textSerial));
        if(cheatSerial!=0)handleCheatReceipt(nativeCheatsStatus(cheatSerial));
        if(settingsDialog!=null&&scaleStatus!=null)scaleStatus.setText(text(R.string.scale_status,desiredScale,nativeTouchUiScale()));
        controlHandler.postDelayed(this,250);
    }};
    private void scheduleQaCrash() {
        String mode;
        try {
            mode = (String) Class.forName("android.os.SystemProperties").getMethod("get", String.class)
                .invoke(null, "debug.port.qa_crash");
        } catch (ReflectiveOperationException | RuntimeException e) {
            return;
        }
        final int signal;
        switch (mode) {
        case "java": signal = 0; break;
        case "segv": signal = android.system.OsConstants.SIGSEGV; break;
        case "abrt": signal = android.system.OsConstants.SIGABRT; break;
        case "bus": signal = android.system.OsConstants.SIGBUS; break;
        default: return;
        }
        controlHandler.postDelayed(() -> {
            if (active != this || !started) return;
            if (signal == 0) throw new RuntimeException("QA game Java crash");
            try {
                android.system.Os.kill(android.system.Os.getpid(), signal);
            } catch (android.system.ErrnoException e) {
                throw new IllegalStateException("QA game signal " + signal, e);
            }
        }, 10_000);
    }

    static String text(int resource,Object...args){
        if(active==null)return "";
        android.content.Context context=active.strings==null?active:active.strings;
        return resource==R.string.loading?GamePreferences.loadingText(context.getString(R.string.loading),active.isCastaway()?GamePreferences.CASTAWAY:GamePreferences.LEGACY):context.getString(resource,args);
    }
    static void touchNotice(String text){if(active!=null)Toast.makeText(active,text,Toast.LENGTH_LONG).show();}
    static void touchCheatMenuHint(){
        if(active!=null&&GamePreferences.takeCheatMenuHint(active.getIntent().getStringExtra("userdata")!=null))
            touchNotice(text(R.string.cheat_menu_hint));
    }
    static void touchSettingsRequested(){if(active!=null)active.showTouchSettings();}
    static void touchTextRequested(float x,float y){if(active!=null)active.showTextEditor(x,y);}
    static void touchObjectControlsChanged(){if(active!=null)active.refreshObjectControls();}
    static void touchCheatsRequested(){if(active!=null)active.showCheats();}
    static final class WorldTarget {
        final int x,y,anchorX,anchorY;
        final long key;
        final byte[] name;
        WorldTarget(int x,int y,int anchorX,int anchorY,long key,byte[] name){
            this.x=x;this.y=y;this.anchorX=anchorX;this.anchorY=anchorY;this.key=key;this.name=name;
        }
    }
    static void chooseWorldTarget(WorldTarget[] targets,long gameSize,java.util.function.BooleanSupplier current,
            java.util.function.Consumer<WorldTarget> choose){
        GameActivity activity=active;
        if(activity==null||!activity.started||!activity.hasWindowFocus()||activity.inputOverlayOpen()||!current.getAsBoolean())return;
        int width=activity.root.getWidth(),height=activity.root.getHeight();
        android.graphics.Rect safeArea=new android.graphics.Rect(activity.safeLeft,activity.safeTop,
                width-activity.safeRight,height-activity.safeBottom);
        WorldTargetMenu menu=new WorldTargetMenu(activity,width,height,safeArea,gameSize,targets,current,(source,target)->{
            if(activity.targetMenu!=source)return;
            boolean valid=active==activity&&source.isCurrent();
            activity.closeTargetMenu();
            if(valid)choose.accept(target);
        });
        menu.setOnClickListener(v->{if(activity.targetMenu==v)activity.closeTargetMenu();});
        activity.targetMenu=menu;
        activity.touch.setBlocked(true);
        if(activity.gamepad!=null)activity.gamepad.setEnabledInput(false);
        activity.root.addView(menu,new FrameLayout.LayoutParams(-1,-1));
    }
    private void closeTargetMenu(){
        if(targetMenu==null)return;
        root.removeView(targetMenu);targetMenu=null;
        if(active==this&&started){
            boolean enabled=hasWindowFocus()&&!inputOverlayOpen();
            touch.setBlocked(!enabled);
            if(gamepad!=null)gamepad.setEnabledInput(enabled);
        }
    }
    private boolean inputOverlayOpen(){return settingsDialog!=null||textDialog!=null||cheatUi()||targetMenu!=null||toolMenu!=null;}
    boolean touchBlockJustified(){return !hasWindowFocus()||inputOverlayOpen()||cheatSerial!=0||toolMenu!=null
            ||targetMenu!=null||active!=this||!started;}
    static void logTouchDrop(String message){
        GameActivity activity=active;
        if(message.startsWith("[touch-drop] reason="))message+=" focus="+(activity!=null&&activity.hasWindowFocus())
                +" overlay="+(activity!=null&&activity.inputOverlayOpen());
        android.util.Log.i("Sims2",message);
    }

    private boolean cheatUi(){return cheatDialog!=null||cheatSerial!=0||toolMenu!=null;}
    private boolean cheatRussian(){return "ru".equals(strings.getResources().getConfiguration().getLocales().get(0).getLanguage());}
    private String[] cheatGroupNames(){return text(R.string.cheat_groups).split("\\|",-1);}
    private String cheatTitle(CheatCommands.Command command){
        return command.name.equalsIgnoreCase("testingcheatsenabled")?text(R.string.cheat_developer)+" ("+command.name+")":command.title(cheatRussian());
    }
    private String cheatHelp(CheatCommands.Command command){
        if(cheatRussian())return command.help(true);
        return cheatTitle(command)+(command.name.equalsIgnoreCase("testingcheatsenabled")?"\n\n"+text(R.string.cheat_developer_help):"")
                +(command.help.isEmpty()?"":"\n\n"+text(R.string.cheat_original_help)+"\n"+command.help);
    }
    private boolean cheatMenuValid(){return active==this&&started&&nativeTouchContext()==cheatMenuContext&&
            nativeTouchGameSize()==cheatMenuSize&&nativeTouchLayoutEpoch()==cheatMenuEpoch;}
    private void showCheats(){
        if(active!=this||!started||inputOverlayOpen()||textSerial!=0)return;
        cheatMenuContext=nativeTouchContext();cheatMenuSize=nativeTouchGameSize();cheatMenuEpoch=nativeTouchLayoutEpoch();
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);
        cheatCatalogRequest=true;handleCheatReceipt(nativeCheatsRequest(null));
    }
    private void showCheatDialog(AlertDialog.Builder builder){
        if(!cheatMenuValid()){
            if(cheatDialog!=null)cheatDialog.dismiss();
            else if(active==this){touch.setBlocked(!hasWindowFocus()||cheatSerial!=0);if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus()&&cheatSerial==0);}
            return;
        }
        AlertDialog previous=cheatDialog;
        AlertDialog next=builder.create();cheatDialog=next;
        if(previous!=null)previous.dismiss();
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);refreshObjectControls();
        next.setOnDismissListener(d->{
            if(cheatDialog!=next)return;
            cheatDialog=null;
            if(active==this){
                if(cheatSerial!=0)nativeCheatsCancel();
                touch.setBlocked(!hasWindowFocus()||cheatSerial!=0);hideSystemUi();
                if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus()&&cheatSerial==0);
            }
        });
        next.show();if(android.os.Build.VERSION.SDK_INT>=29)next.getWindow().getDecorView().setForceDarkAllowed(false);
    }
    private AlertDialog.Builder cheatBuilder(String title){
        return new AlertDialog.Builder(this,R.style.PortDialog).setTitle(title).setNegativeButton(text(R.string.close),null);
    }
    private void showCheatGroups(){
        String[] groups=cheatGroupNames(),labels=groups.clone();
        int[] counts=new int[groups.length];for(CheatCommands.Command command:cheats)counts[command.group()]++;
        for(int i=0;i<labels.length;i++)labels[i]+=" ("+counts[i]+")";
        showCheatDialog(cheatBuilder(text(R.string.cheat_title))
                .setItems(labels,(d,which)->showCheatGroup(which))
                .setNeutralButton(text(R.string.cheat_console),(d,which)->showCheatConsole("","")));
    }
    private void showCheatGroup(int group){
        java.util.List<CheatCommands.Command> items=new java.util.ArrayList<>();
        for(CheatCommands.Command command:cheats)if(command.group()==group)items.add(command);
        String[] labels=new String[items.size()];for(int i=0;i<labels.length;i++)labels[i]=cheatTitle(items.get(i));
        showCheatDialog(cheatBuilder(cheatGroupNames()[group]).setItems(labels,(d,which)->{
            CheatCommands.Command command=items.get(which);showCheatConsole(command.input,cheatHelp(command));
        }).setNeutralButton(text(R.string.cheat_all_groups),(d,which)->showCheatGroups()));
    }
    private void showCheatConsole(String initial,String originalHelp){
        AlertDialog.Builder builder=cheatBuilder(text(R.string.cheat_console_title));
        LinearLayout content=new LinearLayout(builder.getContext());content.setOrientation(LinearLayout.VERTICAL);
        int padding=Math.round(16*getResources().getDisplayMetrics().density);content.setPadding(padding,padding,padding,padding);
        EditText entry=new EditText(builder.getContext());entry.setTextColor(Color.BLACK);entry.setSingleLine(true);
        entry.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        entry.setImeOptions(EditorInfo.IME_ACTION_DONE|EditorInfo.IME_FLAG_NO_EXTRACT_UI);
        entry.setFilters(new InputFilter[]{new InputFilter.LengthFilter(128)});entry.setText(initial);entry.setSelection(entry.length());content.addView(entry);
        TextView help=new TextView(builder.getContext());help.setTextColor(Color.BLACK);
        help.setText(originalHelp.isEmpty()?text(R.string.cheat_console_hint)
                :originalHelp);content.addView(help);
        ScrollView scroll=new ScrollView(builder.getContext());scroll.addView(content);
        builder.setView(scroll).setPositiveButton(text(R.string.cheat_execute),null)
                .setNeutralButton(text(R.string.cheat_all_groups),(d,which)->showCheatGroups());
        showCheatDialog(builder);
        final AlertDialog dialog=cheatDialog;if(dialog==null)return;
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if(cheatDialog!=dialog||!dialog.isShowing()||cheatSerial!=0||!cheatMenuValid())return;
            String command=entry.getText().toString().trim();
            if(command.isEmpty()||command.indexOf('\0')>=0||command.indexOf('\n')>=0||command.indexOf('\r')>=0){entry.setError(text(R.string.invalid_text));return;}
            cheatCatalogRequest=false;handleCheatReceipt(nativeCheatsRequest(command));
        });
        bindCheatSubmit(entry,dialog);
    }
    private void bindCheatSubmit(EditText entry,AlertDialog dialog){
        Runnable submit=()->{if(cheatDialog==dialog&&dialog.isShowing())dialog.getButton(AlertDialog.BUTTON_POSITIVE).performClick();};
        entry.setOnEditorActionListener((v,action,event)->{if(action!=EditorInfo.IME_ACTION_DONE)return false;
            submit.run();return true;});
        // Hardware Enter otherwise falls through to TextView's focus navigation.
        // Consume its pair and repeats; the same enabled Execute button owns admission.
        entry.setOnKeyListener((v,key,event)->{
            if(key!=android.view.KeyEvent.KEYCODE_ENTER&&key!=android.view.KeyEvent.KEYCODE_NUMPAD_ENTER)return false;
            if(event.getAction()==android.view.KeyEvent.ACTION_DOWN&&event.getRepeatCount()==0)submit.run();
            return true;
        });
    }
    private void handleCheatReceipt(long receipt){
        int status=(int)receipt&255,serial=(int)(receipt>>>32);
        if(cheatSerial!=0&&serial!=cheatSerial)return;
        if(status==1){cheatSerial=serial;if(cheatDialog!=null)cheatDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);return;}
        cheatSerial=0;
        if(status==2&&cheatCatalogRequest&&cheatMenuValid()){
            cheats=CheatCommands.parse(nativeCheatsRows(serial));showCheatGroups();return;
        }
        String message=status==2?text(R.string.cheat_command_sent)
                :status==5?text(R.string.cheat_command_cancelled)
                :status==6?text(R.string.wait_command):text(R.string.cheat_command_rejected);
        touchNotice(message);
        if(cheatDialog!=null){
            Button execute=cheatDialog.getButton(AlertDialog.BUTTON_POSITIVE);if(execute!=null)execute.setEnabled(true);
            if(!cheatMenuValid())cheatDialog.dismiss();
        }else if(active==this){touch.setBlocked(!hasWindowFocus());if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus());}
    }

    private Button objectButton(String label,String icon){
        Button button=new Button(this);button.setText(icon);button.setAllCaps(false);
        button.setContentDescription(text(R.string.selected_object,label));button.setTextSize(26);
        button.setTextColor(Color.rgb(35,60,112));button.setMinWidth(0);button.setMinimumWidth(0);
        button.setMinHeight(0);button.setMinimumHeight(0);
        float density=getResources().getDisplayMetrics().density;
        button.setPadding(Math.round(12*density),0,Math.round(12*density),0);
        button.setBackground(objectControlBackground(density));
        return button;
    }
    private android.graphics.drawable.GradientDrawable objectControlBackground(float density){
        android.graphics.drawable.GradientDrawable background=new android.graphics.drawable.GradientDrawable();
        background.setColor(Color.rgb(200,211,239));background.setCornerRadius(22*density);
        background.setStroke(Math.max(1,Math.round(density)),Color.rgb(101,126,169));
        return background;
    }
    private TextView targetRadiusText(int resource,float density){
        TextView view=new TextView(this);
        view.setText(text(resource));view.setTextSize(14);view.setTextColor(Color.rgb(35,60,112));
        int side=Math.round(12*density),vertical=Math.round(8*density);
        view.setPadding(side,vertical,side,vertical);
        view.setBackground(objectControlBackground(density));
        return view;
    }
    private void positionTargetRadiusControls(float density){
        FrameLayout.LayoutParams slider=(FrameLayout.LayoutParams)targetRadiusPanel.getLayoutParams();
        slider.rightMargin=safeRight+Math.round(8*density);
        slider.topMargin=safeTop+Math.round(64*density);
        targetRadiusPanel.setLayoutParams(slider);
        FrameLayout.LayoutParams textLayout=(FrameLayout.LayoutParams)targetRadiusTextPanel.getLayoutParams();
        textLayout.rightMargin=slider.rightMargin+slider.width+Math.round(8*density);
        textLayout.topMargin=slider.topMargin;
        targetRadiusTextPanel.setLayoutParams(textLayout);
    }
    private void createObjectControls(FrameLayout root){
        float density=getResources().getDisplayMetrics().density;
        objectControls=new LinearLayout(this);objectControls.setOrientation(LinearLayout.VERTICAL);objectControls.setVisibility(View.GONE);
        rotateLeftButton=objectButton(text(R.string.rotate_left),"↺");rotateButton=objectButton(text(R.string.rotate),"↻");placeButton=objectButton(text(R.string.place),"✓");cancelButton=objectButton(text(R.string.cancel),"×");
        android.graphics.drawable.GradientDrawable rotateBackground=objectControlBackground(density);
        rotateBackground.setColor(Color.rgb(35,60,112));
        rotateButton.setBackground(rotateBackground);rotateButton.setTextColor(Color.WHITE);
        android.graphics.drawable.GradientDrawable leftBackground=objectControlBackground(density);
        leftBackground.setColor(Color.rgb(35,60,112));
        rotateLeftButton.setBackground(leftBackground);rotateLeftButton.setTextColor(Color.WHITE);
        rotateLeftButton.setContentDescription(text(R.string.rotate_left));rotateLeftButton.setVisibility(View.GONE);
        rotateButton.setContentDescription(text(R.string.rotate));
        objectCost=new TextView(this);objectCost.setTextColor(Color.WHITE);objectCost.setTextSize(16);objectCost.setGravity(android.view.Gravity.CENTER);
        objectControls.addView(objectCost);
        for(Button button:new Button[]{rotateLeftButton,rotateButton,placeButton,cancelButton}){
            LinearLayout.LayoutParams layout=new LinearLayout.LayoutParams(Math.round(52*density),Math.round(48*density));
            layout.leftMargin=layout.rightMargin=Math.round(4*density);objectControls.addView(button,layout);
        }
        FrameLayout.LayoutParams layout=new FrameLayout.LayoutParams(-2,-2,android.view.Gravity.RIGHT|android.view.Gravity.CENTER_VERTICAL);
        layout.rightMargin=Math.round(8*density);root.addView(objectControls,layout);
        heightControls=new LinearLayout(this);heightControls.setOrientation(LinearLayout.VERTICAL);heightControls.setVisibility(View.GONE);
        raiseButton=objectButton(text(R.string.raise_object),"↑");lowerButton=objectButton(text(R.string.lower_object),"↓");
        int heightDirection=1;
        for(Button button:new Button[]{raiseButton,lowerButton}){
            button.setContentDescription(text(heightDirection>0?R.string.raise_object:R.string.lower_object));
            LinearLayout.LayoutParams item=new LinearLayout.LayoutParams(Math.round(52*density),Math.round(48*density));
            item.leftMargin=item.rightMargin=Math.round(4*density);heightControls.addView(button,item);
            bindHeightButton(button,heightDirection);heightDirection=-1;
        }
        FrameLayout.LayoutParams heightLayout=new FrameLayout.LayoutParams(-2,-2,android.view.Gravity.RIGHT|android.view.Gravity.TOP);
        heightLayout.rightMargin=heightLayout.topMargin=Math.round(8*density);root.addView(heightControls,heightLayout);
        rotateLeftButton.setOnClickListener(v->{if(active==this&&started)touch.rotateDecorationLeft();refreshObjectControls();});
        rotateButton.setOnClickListener(v->{if(active==this&&started)touch.rotateObjectPreview();refreshObjectControls();});
        placeButton.setOnClickListener(v->{if(active==this&&started){if(touch.townLotControlsVisible())touch.placeTownLot();else touch.placeObjectPreview();}refreshObjectControls();});
        cancelButton.setOnClickListener(v->{if(active==this&&started){if(touch.townLotControlsVisible())touch.cancelTownLot();else touch.cancelObjectPreview();}refreshObjectControls();});
        helpButton=objectButton(text(R.string.interface_settings),"⚙");
        helpButton.setContentDescription(text(R.string.interface_settings));helpButton.setVisibility(View.GONE);
        FrameLayout.LayoutParams helpLayout=new FrameLayout.LayoutParams(Math.round(52*density),Math.round(48*density),android.view.Gravity.RIGHT|android.view.Gravity.TOP);
        helpLayout.rightMargin=helpLayout.topMargin=Math.round(8*density);root.addView(helpButton,helpLayout);
        helpButton.setOnClickListener(v->{if(active==this&&started)showTouchSettings();});
        testingCheats=new CheckBox(this);
        testingCheats.setText("testingcheats");
        testingCheats.setTextColor(Color.rgb(35,60,112));
        testingCheats.setButtonTintList(ColorStateList.valueOf(Color.rgb(35,60,112)));
        testingCheats.setBackground(objectControlBackground(density));
        testingCheats.setMinHeight(Math.round(48*density));
        testingCheats.setPadding(Math.round(6*density),0,Math.round(12*density),0);
        testingCheats.setVisibility(View.GONE);
        testingCheats.setOnCheckedChangeListener((view,checked)->{touch.testingCheats(checked);nativeTestingCheatsShift(checked);});
        FrameLayout.LayoutParams cheatsLayout=new FrameLayout.LayoutParams(-2,-2,helpLayout.gravity);
        cheatsLayout.rightMargin=helpLayout.rightMargin;cheatsLayout.topMargin=helpLayout.topMargin;
        root.addView(testingCheats,cheatsLayout);
        targetRadiusPanel=new FrameLayout(this);
        targetRadiusPanel.setClipChildren(false);
        targetRadiusPanel.setBackground(objectControlBackground(density));
        targetRadiusPanel.setVisibility(View.GONE);
        int sliderLength=Math.round(144*density),sliderWidth=Math.round(52*density);
        SeekBar radius=new SeekBar(this);
        radius.setRotation(-90);
        radius.setLayoutDirection(View.LAYOUT_DIRECTION_LTR);
        radius.setMax(GamePreferences.MAX_TARGET_RADIUS-GamePreferences.MIN_TARGET_RADIUS);
        int savedRadius=GamePreferences.targetRadius();
        radius.setProgress(savedRadius-GamePreferences.MIN_TARGET_RADIUS);
        radius.setContentDescription(text(R.string.target_area_diameter,2*savedRadius));
        radius.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar bar,int progress,boolean user){
                if(!user)return;
                int selected=progress+GamePreferences.MIN_TARGET_RADIUS;
                GamePreferences.targetRadius(selected);
                bar.setContentDescription(text(R.string.target_area_diameter,2*selected));
                targetRadiusHint.setVisibility(View.GONE);
                touch.showTargetArea(selected);
            }
            public void onStartTrackingTouch(SeekBar bar){targetRadiusHint.setVisibility(View.GONE);}
            public void onStopTrackingTouch(SeekBar bar){}
        });
        targetRadiusPanel.addView(radius,new FrameLayout.LayoutParams(sliderLength,sliderWidth,android.view.Gravity.CENTER));
        int sliderGravity=android.view.Gravity.RIGHT|android.view.Gravity.TOP;
        root.addView(targetRadiusPanel,new FrameLayout.LayoutParams(sliderWidth,sliderLength,sliderGravity));
        targetRadiusTextPanel=new LinearLayout(this);
        targetRadiusTextPanel.setOrientation(LinearLayout.VERTICAL);
        targetRadiusTextPanel.setGravity(android.view.Gravity.RIGHT);
        targetRadiusTextPanel.setVisibility(View.GONE);
        targetRadiusTextPanel.addView(targetRadiusText(R.string.target_area_label,density),new LinearLayout.LayoutParams(-2,-2));
        targetRadiusHint=targetRadiusText(R.string.target_area_hint,density);
        targetRadiusHint.setVisibility(View.GONE);
        LinearLayout.LayoutParams hintLayout=new LinearLayout.LayoutParams(Math.round(248*density),-2);
        hintLayout.topMargin=Math.round(6*density);
        targetRadiusTextPanel.addView(targetRadiusHint,hintLayout);
        root.addView(targetRadiusTextPanel,new FrameLayout.LayoutParams(-2,-2,sliderGravity));
        positionTargetRadiusControls(density);
        toolsButton=objectButton(text(R.string.tools_menu),"…");
        toolsButton.setContentDescription(text(R.string.tools_menu));toolsButton.setVisibility(View.GONE);
        FrameLayout.LayoutParams toolsLayout=new FrameLayout.LayoutParams(Math.round(52*density),Math.round(48*density),android.view.Gravity.RIGHT|android.view.Gravity.BOTTOM);
        toolsLayout.rightMargin=toolsLayout.bottomMargin=Math.round(8*density);root.addView(toolsButton,toolsLayout);
        toolsButton.setOnClickListener(v->showToolMenu());
        toolsButton.setOnLongClickListener(v->{showToolMenu();return true;});
        buildButtons=new BuildButtons(this,()->active==this&&started,()->{touch.removeDecoration();refreshObjectControls();});
        FrameLayout.LayoutParams buildLayout=new FrameLayout.LayoutParams(-2,-2,android.view.Gravity.TOP|android.view.Gravity.LEFT);
        buildLayout.leftMargin=buildLayout.topMargin=Math.round(8*density);root.addView(buildButtons,buildLayout);
        photoControls=new LinearLayout(this);
        photoControls.setVisibility(View.GONE);
        Button shoot=objectButton(text(R.string.take_photo),text(R.string.take_photo));
        Button dismiss=objectButton(text(R.string.cancel),text(R.string.cancel));
        shoot.setOnClickListener(v->photoKey(0x43));
        dismiss.setOnClickListener(v->photoKey(0x1B));
        for(Button button:new Button[]{shoot,dismiss}){
            button.setTextSize(14);button.setPadding(Math.round(12*density),0,Math.round(12*density),0);
            LinearLayout.LayoutParams buttonLayout=new LinearLayout.LayoutParams(-2,Math.round(48*density));
            buttonLayout.leftMargin=Math.round(6*density);
            photoControls.addView(button,buttonLayout);
        }
        FrameLayout.LayoutParams photoLayout=new FrameLayout.LayoutParams(-2,-2,android.view.Gravity.RIGHT|android.view.Gravity.BOTTOM);
        photoLayout.rightMargin=photoLayout.bottomMargin=Math.round(8*density);
        root.addView(photoControls,photoLayout);
    }
    private boolean canUsePhotoControls(int mode){
        return active==this&&started&&mode==TouchLayer.LIVE&&!inputOverlayOpen()&&nativeTouchPhoto();
    }
    private void photoKey(int key){
        if(canUsePhotoControls(nativeTouchContext()))touch.controllerKey(key);
    }
    private FrameLayout.LayoutParams fpsLayout() {
        FrameLayout.LayoutParams layout = new FrameLayout.LayoutParams(-1, -1);
        layout.setMargins(safeLeft, safeTop, safeRight, safeBottom);
        return layout;
    }

    private void updateFpsOverlay() {
        if (!firstFrame || active != this || !hasWindowFocus()) {
            stopFpsOverlay();
            return;
        }
        String mode = launch.option("fps_counter");
        if (!"1".equals(mode) && !"2".equals(mode)) mode = "0";
        if (!mode.equals(fpsMode)) {
            if (fpsOverlay != null) {
                stopFpsOverlay();
                root.removeView(fpsOverlay);
                fpsOverlay = null;
            }
            fpsMode = mode;
            fpsOverlay = FpsOverlay.create(this, mode, GameActivity::nativeFrameTimes,
                GameActivity::fpsRenderer, GameActivity::nativeFpsLimit, GameActivity::nativeGpuStrings);
            if (fpsOverlay != null) root.addView(fpsOverlay, 1, fpsLayout());
        }
        if (fpsOverlay != null) {
            fpsOverlay.setVisibility(View.VISIBLE);
            fpsOverlay.start();
        }
    }

    /** The selected renderer could not start or lost its GPU device (android/render/s2r_core.c
     *  s2r_renderer_failed, from the render thread). No other renderer or driver takes over: the launcher
     *  opens, offers its next renderer, and this process ends (owner's decision, 24 November 2026). The
     *  native record (renderer_failure.h, `recorded`) carries the time since the first frame the renderer
     *  presented, which this side learns only at its next HUD poll: it is kept, and Launch.rendererFailed,
     *  which writes the record from the Java side's first frame, runs only when the native one is missing. */
    protected final void nativeRendererFailed(String reason, boolean deviceLost, boolean recorded) {
        android.util.Log.e("Sims2", "renderer failure (" + (deviceLost ? "GPU device lost" : "did not start") + "): " + reason);
        if (!recorded) launch.rendererFailed(reason, deviceLost);
        Launch.openLauncher(this, launch.distribution());
        finish();
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    private static String fpsRenderer() {
        switch (nativeRendererActive()) {
            case 1: return "gles";
            case 2: return "vulkan";
            case 3: return "vulkan (turnip)";
            case 4: return "vulkan (panvk)";
            default: return "initializing";
        }
    }

    private void stopFpsOverlay() {
        if (fpsOverlay != null) {
            fpsOverlay.stop();
            fpsOverlay.setVisibility(View.GONE);
        }
    }
    private boolean toolMenuValid(){
        return active==this&&started&&(toolMenuContext==TouchLayer.BUY||toolMenuContext==TouchLayer.BUILD)
                &&nativeTouchContext()==toolMenuContext&&nativeTouchGameSize()==toolMenuSize&&nativeTouchLayoutEpoch()==toolMenuEpoch;
    }
    private void closeToolMenu(){
        if(toolMenu==null)return;
        root.removeView(toolMenu);toolMenu=null;
        if(active==this){touch.setBlocked(!hasWindowFocus()||settingsDialog!=null||textDialog!=null||cheatDialog!=null||cheatSerial!=0);
            if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus()&&settingsDialog==null&&textDialog==null&&cheatDialog==null&&cheatSerial==0);}
        refreshObjectControls();
    }
    private void showToolMenu(){
        if(active!=this||!started||inputOverlayOpen()||textSerial!=0||!GamePreferences.showGameTools())return;
        toolMenuContext=nativeTouchContext();toolMenuSize=nativeTouchGameSize();toolMenuEpoch=nativeTouchLayoutEpoch();
        if(!toolMenuValid())return;
        releaseBuildButtons();
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);
        toolMenu=ToolWheel.create(this,root.getHeight(),action->!isCastaway()||action!=ToolWheel.ANGLE_45,this::objectButton,selected->{
            boolean valid=toolMenuValid();int mode=toolMenuContext;long size=toolMenuSize,epoch=toolMenuEpoch;
            closeToolMenu();
            if(valid&&!nativeTouchToolMenu(selected,mode,size,epoch))touchNotice(text(R.string.choose_tool));
        },this::closeToolMenu);
        root.addView(toolMenu,new FrameLayout.LayoutParams(-1,-1));refreshObjectControls();
    }
    private void stopHeightRepeat(){
        if(heightRepeat!=null)controlHandler.removeCallbacks(heightRepeat);
        heightRepeat=null;
    }
    private void bindHeightButton(Button button,int direction){
        button.setOnClickListener(v->{
            boolean sent=active==this&&started&&touch.heightObjectPreview(direction);
            android.util.Log.i("Sims2","[height-button] dir="+direction+" visible="+(heightControls.getVisibility()==View.VISIBLE)+" sent="+sent);
        });
        button.setOnTouchListener((v,event)->{
            switch(event.getActionMasked()){
                case android.view.MotionEvent.ACTION_DOWN:
                    stopHeightRepeat();button.setPressed(true);button.performClick();
                    final long token=nativeTouchToolToken(),size=nativeTouchGameSize(),epoch=nativeTouchLayoutEpoch();
                    final int mode=nativeTouchContext();
                    heightRepeat=new Runnable(){public void run(){
                        if(active!=GameActivity.this||!started||!hasWindowFocus()||heightControls.getVisibility()!=View.VISIBLE||
                                !GamePreferences.objectHeightButtons()||!touch.objectControlsVisible()||
                                token!=nativeTouchToolToken()||size!=nativeTouchGameSize()||epoch!=nativeTouchLayoutEpoch()||mode!=nativeTouchContext()){
                            button.setPressed(false);stopHeightRepeat();return;
                        }
                        touch.heightObjectPreview(direction);controlHandler.postDelayed(this,150);
                    }};
                    controlHandler.postDelayed(heightRepeat,400);return true;
                case android.view.MotionEvent.ACTION_MOVE:
                    if(event.getX()<0||event.getY()<0||event.getX()>=button.getWidth()||event.getY()>=button.getHeight()){
                        button.setPressed(false);stopHeightRepeat();
                    }
                    return true;
                case android.view.MotionEvent.ACTION_UP:
                case android.view.MotionEvent.ACTION_CANCEL:
                    button.setPressed(false);stopHeightRepeat();return true;
            }
            return true;
        });
    }
    private void releaseBuildButtons(){if(buildButtons!=null)buildButtons.release();}
    private void refreshObjectControls(){
        if(objectControls==null||touch==null)return;
        boolean controlsAllowed=active==this&&started&&!inputOverlayOpen();
        boolean visible=controlsAllowed&&touch.objectControlsVisible(),townLot=controlsAllowed&&touch.townLotControlsVisible();
        objectControls.setVisibility(visible||townLot?View.VISIBLE:View.GONE);
        boolean height=visible&&!isCastaway()&&GamePreferences.objectHeightButtons()&&nativeTouchObjectHeightCapable(nativeTouchToolToken());
        heightControls.setVisibility(height?View.VISIBLE:View.GONE);
        if(!height)stopHeightRepeat();
        raiseButton.setEnabled(height);lowerButton.setEnabled(height);
        placeButton.setVisibility(View.VISIBLE);cancelButton.setVisibility(View.VISIBLE);
        int mode=nativeTouchContext();
        int decoration=controlsAllowed&&firstFrame?touch.decoration():0;
        if(decoration==TouchLayer.DECORATION_HAND||decoration==TouchLayer.DECORATION_PICKED)buildButtons.refreshDecoration(touch.removesDecorations());
        else buildButtons.refresh(controlsAllowed&&firstFrame&&touch.buildMode(mode));
        boolean bothWays=townLot&&decoration>=TouchLayer.DECORATION_NEW;
        if(bothWays!=(rotateLeftButton.getVisibility()==View.VISIBLE)){
            rotateLeftButton.setVisibility(bothWays?View.VISIBLE:View.GONE);
            rotateButton.setContentDescription(text(bothWays?R.string.rotate_right:R.string.rotate));
        }
        boolean developerCheats=nativeTestingCheats();
        if(!developerCheats&&testingCheats.isChecked())testingCheats.setChecked(false);
        boolean cheatToggle=controlsAllowed&&firstFrame&&developerCheats&&mode==TouchLayer.LIVE;
        if(isCastaway()){
            int blocked=mode&(TouchLayer.MODAL|TouchLayer.OPTIONS|TouchLayer.CHOOSER|TouchLayer.TEXT_FOCUS|TouchLayer.CAS);
            cheatToggle=controlsAllowed&&firstFrame&&developerCheats&&(mode&TouchLayer.LIVE)!=0&&blocked==0;
        }
        testingCheats.setVisibility(cheatToggle?View.VISIBLE:View.GONE);
        if(cheatToggle&&hasWindowFocus()&&GamePreferences.takeTestingCheatsHint(getIntent().hasExtra("userdata")))
            touchNotice(text(R.string.testing_cheats_hint));
        photoControls.setVisibility(canUsePhotoControls(mode)?View.VISIBLE:View.GONE);
        boolean help=active==this&&started&&!inputOverlayOpen()&&
                (mode&(TouchLayer.OPTIONS|TouchLayer.MODAL|TouchLayer.LOADING|TouchLayer.TEXT_FOCUS))==TouchLayer.OPTIONS;
        helpButton.setVisibility(help?View.VISIBLE:View.GONE);
        boolean targetArea=help&&hasWindowFocus()&&touch.optionsInLot(mode);
        targetRadiusPanel.setVisibility(targetArea?View.VISIBLE:View.GONE);
        targetRadiusTextPanel.setVisibility(targetArea?View.VISIBLE:View.GONE);
        if(!targetArea)targetRadiusHint.setVisibility(View.GONE);
        else if(!GamePreferences.targetRadiusHintShown()){
            targetRadiusHint.setVisibility(View.VISIBLE);
            GamePreferences.markTargetRadiusHintShown();
        }
        touch.showTargetArea(targetArea?GamePreferences.targetRadius():0);
        boolean tools=active==this&&started&&!inputOverlayOpen()&&GamePreferences.showGameTools()&&
                (mode==TouchLayer.BUY||mode==TouchLayer.BUILD);
        toolsButton.setVisibility(tools?View.VISIBLE:View.GONE);
        int cost=visible?nativeTouchObjectCost():-1;
        objectCost.setText(cost>=0?"§ "+cost:"");objectCost.setVisibility(cost>=0?View.VISIBLE:View.GONE);
        boolean ready=visible&&touch.canUseObjectPreview(),townReady=townLot&&touch.canPlaceTownLot();
        rotateButton.setEnabled(ready||townLot);placeButton.setEnabled(ready||townReady);
        cancelButton.setEnabled((visible&&touch.canCancelObject())||(townLot&&touch.canCancelTownLot()));
        rotateButton.setAlpha(ready||townLot?1:.45f);placeButton.setAlpha(ready||townReady?1:.45f);
    }

    private void applySafeInsets(android.view.WindowInsets insets){
        android.graphics.Rect safe=SafeInsets.read(insets);
        int left=safe.left,top=safe.top,right=safe.right,bottom=safe.bottom;
        if(left==safeLeft&&top==safeTop&&right==safeRight&&bottom==safeBottom)return;
        safeLeft=left;safeTop=top;safeRight=right;safeBottom=bottom;
        closeTargetMenu();
        if(touch!=null)touch.releaseAll();
        FrameLayout.LayoutParams layout=(FrameLayout.LayoutParams)objectControls.getLayoutParams();
        layout.leftMargin=left;layout.rightMargin=right+Math.round(8*getResources().getDisplayMetrics().density);
        layout.topMargin=top;layout.bottomMargin=bottom;objectControls.setLayoutParams(layout);
        FrameLayout.LayoutParams heightLayout=(FrameLayout.LayoutParams)heightControls.getLayoutParams();
        heightLayout.rightMargin=right+Math.round(8*getResources().getDisplayMetrics().density);
        heightLayout.topMargin=top+Math.round(8*getResources().getDisplayMetrics().density);heightControls.setLayoutParams(heightLayout);
        FrameLayout.LayoutParams helpLayout=(FrameLayout.LayoutParams)helpButton.getLayoutParams();
        helpLayout.leftMargin=left;helpLayout.rightMargin=right+Math.round(8*getResources().getDisplayMetrics().density);
        helpLayout.topMargin=top+Math.round(8*getResources().getDisplayMetrics().density);helpLayout.bottomMargin=bottom;helpButton.setLayoutParams(helpLayout);
        FrameLayout.LayoutParams cheatsLayout=(FrameLayout.LayoutParams)testingCheats.getLayoutParams();
        cheatsLayout.rightMargin=helpLayout.rightMargin;cheatsLayout.topMargin=helpLayout.topMargin;
        testingCheats.setLayoutParams(cheatsLayout);
        positionTargetRadiusControls(getResources().getDisplayMetrics().density);
        FrameLayout.LayoutParams buildLayout=(FrameLayout.LayoutParams)buildButtons.getLayoutParams();
        buildLayout.leftMargin=left+Math.round(8*getResources().getDisplayMetrics().density);
        buildLayout.topMargin=top+Math.round(8*getResources().getDisplayMetrics().density);buildButtons.setLayoutParams(buildLayout);
        FrameLayout.LayoutParams toolsLayout=(FrameLayout.LayoutParams)toolsButton.getLayoutParams();
        toolsLayout.rightMargin=right+Math.round(8*getResources().getDisplayMetrics().density);
        toolsLayout.bottomMargin=bottom+Math.round(8*getResources().getDisplayMetrics().density);toolsButton.setLayoutParams(toolsLayout);
        if(fpsOverlay!=null)fpsOverlay.setLayoutParams(fpsLayout());
        FrameLayout.LayoutParams photoLayout=(FrameLayout.LayoutParams)photoControls.getLayoutParams();
        photoLayout.rightMargin=toolsLayout.rightMargin;photoLayout.bottomMargin=toolsLayout.bottomMargin;
        photoControls.setLayoutParams(photoLayout);
    }

    static String userdataName(String requested){
        if(requested==null)return "userdata";
        if(!requested.matches("userdata-qa-[A-Za-z0-9_-]{1,64}"))throw new IllegalArgumentException("Invalid QA profile name");
        return requested;
    }

    String distributionId(){return GamePreferences.LEGACY;}
    private DesktopInput desktop;
    private boolean isCastaway(){return GamePreferences.CASTAWAY.equals(distributionId());}

    static File profile(File base,boolean castaway,String requested){
        return new File(base,(castaway?"castaway-":"")+userdataName(requested));
    }

    static String displayRates(android.view.Display display){
        android.view.Display.Mode current=display.getMode();
        java.util.TreeSet<Integer> rates=new java.util.TreeSet<>();
        for(android.view.Display.Mode mode:display.getSupportedModes())
            if(mode.getPhysicalWidth()==current.getPhysicalWidth()&&mode.getPhysicalHeight()==current.getPhysicalHeight()){
                int hz=Math.round(mode.getRefreshRate());if(hz>=30&&hz<=240)rates.add(hz);
            }
        StringBuilder list=new StringBuilder();
        for(int hz:rates){if(list.length()>0)list.append(',');list.append(hz);}
        return list.toString();
    }

    // Lowest divisor wins; ties choose the lower panel rate, then the lower mode ID.
    // Thus native 60/1 beats 120/2; 120/2 is used only without native 60 Hz.
    static android.view.Display.Mode displayMode(android.view.Display display,int fps){
        android.view.Display.Mode current=display.getMode(),best=null;
        int bestDivisor=4;
        for(android.view.Display.Mode mode:display.getSupportedModes()){
            if(mode.getPhysicalWidth()!=current.getPhysicalWidth()||mode.getPhysicalHeight()!=current.getPhysicalHeight())continue;
            float hz=mode.getRefreshRate();
            int divisor=fps>0?Math.round(hz/fps):1;
            if(fps>0&&(divisor<1||divisor>3||Math.abs(hz/divisor-fps)>0.51f))continue;
            if(best==null||(fps==0?hz>best.getRefreshRate():divisor<bestDivisor||divisor==bestDivisor&&hz<best.getRefreshRate())
                    ||divisor==bestDivisor&&hz==best.getRefreshRate()&&mode.getModeId()<best.getModeId()){
                best=mode;bestDivisor=divisor;
            }
        }
        return best==null?current:best;
    }
    static String frameRates(android.view.Display display){
        java.util.TreeSet<Integer> rates=new java.util.TreeSet<>();
        for(String rate:displayRates(display).split(",")){
            if(rate.isEmpty())continue;
            int hz=Integer.parseInt(rate);
            for(int divisor=1;divisor<=3;divisor++){
                int fps=Math.round((float)hz/divisor);
                if(fps>=15&&fps<=240)rates.add(fps);
            }
        }
        StringBuilder list=new StringBuilder();
        for(int fps:rates){if(list.length()>0)list.append(',');list.append(fps);}
        return list.toString();
    }
    private int appliedDisplayFps=-1;
    private void applyDisplayRate(int fps){
        if(appliedDisplayFps==fps)return;
        android.view.Display display=getWindowManager().getDefaultDisplay();
        android.view.Display.Mode mode=displayMode(display,fps);
        WindowManager.LayoutParams attributes=getWindow().getAttributes();
        attributes.preferredDisplayModeId=mode.getModeId();
        getWindow().setAttributes(attributes);
        preferredRefreshRate=mode.getRefreshRate();appliedDisplayFps=fps;
        if(android.os.Build.VERSION.SDK_INT>=30&&graphicsView!=null&&graphicsView.getHolder().getSurface().isValid())
            graphicsView.getHolder().getSurface().setFrameRate(preferredRefreshRate,Surface.FRAME_RATE_COMPATIBILITY_DEFAULT);
        nativeDisplayMode(mode.getModeId(),preferredRefreshRate,fps,fps>0?Math.round(preferredRefreshRate/fps):1);
        // Request the selected panel mode; native renderers pace the effective FPS with FIFO/vsync.
        android.util.Log.i("Sims2","[settings] display mode="+mode.getModeId()+" panel="+preferredRefreshRate+
                " fps="+fps+" divisor="+(fps>0?Math.round(preferredRefreshRate/fps):1)+" swap interval=1 (native pacing)");
    }

    @Override protected void onCreate(Bundle state) {
        setTheme(R.style.PortGame); // before the window exists: MIUI asks the theme of the window
        super.onCreate(state);
        if(returnToEngineOwner())return;
        GamePreferences.initControls(this);
        int sharedUiScale=GamePreferences.uiScaleChoice();
        if(sharedUiScale>0)try{android.system.Os.setenv("PORT_CONTROL_UI_SCALE",Integer.toString(sharedUiScale),true);}
        catch(android.system.ErrnoException error){android.util.Log.e("Sims2","Could not apply shared UI scale",error);}
        // The activity/process determines the title, even for explicit QA intents.
        getIntent().putExtra(Launch.EXTRA_DISTRIBUTION,distributionId());
        launch=Launch.attach(this);
        boolean castaway=isCastaway();
        String castawayLanguage=castaway?launch.option("castaway_language"):null;
        String selectedLanguage=System.getenv("S2_STEAM_LANGUAGE");
        if(selectedLanguage==null||selectedLanguage.isEmpty())selectedLanguage=System.getenv("S2_LANGUAGE");
        if(selectedLanguage==null||selectedLanguage.isEmpty())selectedLanguage=castaway?castawayLanguage:launch.option("game_language");
        android.content.res.Configuration language=new android.content.res.Configuration(getResources().getConfiguration());
        language.setLocale(GamePreferences.gameLocale(selectedLanguage,java.util.Locale.getDefault()));strings=createConfigurationContext(language);
        setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC);
        if(android.os.Build.VERSION.SDK_INT>=33)getOnBackInvokedDispatcher().registerOnBackInvokedCallback(0,this::onBackPressed);
        touch = new TouchLayer(this,castaway);
        try{
            android.system.Os.setenv("S2_SYSTEM_LANGUAGE",GamePreferences.systemLanguage(java.util.Locale.getDefault()),true);
            if(castaway)android.system.Os.setenv("PORT_OPTION_GAME_LANGUAGE",castawayLanguage==null?"system":castawayLanguage,true);
        }catch(android.system.ErrnoException e){android.util.Log.w("Sims2","Game language: "+e);}
        if (active != null && active != this) {
            active.controlHandler.removeCallbacks(active.updateControls);
            active.stopFpsOverlay();
            active.closeTargetMenu();
            active.cancelTextSession();
            if (active.touch != null) {
                if(active.started){touch.takePendingCommand(active.touch);active.touch.releaseAll();}
                active.touch.releaseLocal();
            }
        }
        active = this;
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        if(android.os.Build.VERSION.SDK_INT>=30)getWindow().setDecorFitsSystemWindows(false);
        WindowManager.LayoutParams attributes = getWindow().getAttributes();
        /* The whole panel, the camera cutout's edge included (the game's
         * resolution follows the surface: sims2_settings.c). */
        if (android.os.Build.VERSION.SDK_INT >= 28)
            attributes.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
        /* The display's fastest mode at its resolution (120 Hz panels run
         * apps at 60 otherwise); the game's Frame Rate Limit paces within it. */
        if (android.os.Build.VERSION.SDK_INT >= 23) {
            android.view.Display display = getWindowManager().getDefaultDisplay();
            android.view.Display.Mode current = display.getMode(), best = current;
            for (android.view.Display.Mode m : display.getSupportedModes())
                if (m.getPhysicalWidth() == current.getPhysicalWidth() && m.getPhysicalHeight() == current.getPhysicalHeight()
                        && m.getRefreshRate() > best.getRefreshRate()) best = m;
            attributes.preferredDisplayModeId = best.getModeId();
            preferredRefreshRate = best.getRefreshRate();
            try{android.system.Os.setenv("S2_DISPLAY_RATES",displayRates(display),true);
                android.system.Os.setenv("S2_FRAME_RATES",frameRates(display),true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","Display rates: "+failure);}
        }
        getWindow().setAttributes(attributes);
        hideSystemUi();
        base = new File(Environment.getExternalStorageDirectory(), "Sims2");
        String archiveProblem=launch.archiveProblem();
        if(archiveProblem!=null){
            launch.failed(archiveProblem);Launch.openLauncher(this,launch.distribution());finish();return;
        }
        String requestedProfile=getIntent().getStringExtra("userdata");
        boolean qa=requestedProfile!=null;
        File data;
        try{data=profile(base,castaway,requestedProfile);}
        catch(IllegalArgumentException failure){launch.failed(failure.getMessage());Launch.openLauncher(this,launch.distribution());finish();return;}
        try(NeighborhoodBackup.Guard guard=NeighborhoodBackup.tryLock(getFilesDir())){
            if(guard==null)throw new IOException("Neighborhood operation in progress");
            SaveImport.recover(data);
            java.nio.file.Path profile=Files.createDirectories(data.toPath());
            Files.delete(Files.createTempFile(profile,"s2-write-",".tmp"));
        }catch(IOException failure){
            android.util.Log.w("Sims2","Cannot write game profile "+data,failure);
            String message=failure.getMessage();
            boolean denied=failure instanceof java.nio.file.AccessDeniedException
                    ||message!=null&&(message.contains("Permission denied")||message.contains("Read-only file system"));
            if(denied)launch.storageFailed(text(R.string.profile_write_denied,data.getPath()));
            else launch.failed(text(R.string.profile_open_failed,data.getPath(),message==null?failure.toString():message));
            Launch.openLauncher(this,launch.distribution());finish();return;
        }
        galleryProfile = data;
        damagedPackageNotice = new DamagedPackageNotice(data);
        /* The first start of a build unpacks the engine from the APK (NativeLibrary, a few seconds):
         * a progress screen while it runs off the UI thread, then this activity anew with the library
         * in place. Nothing native is called before that. */
        if(NativeLibrary.needsUnpack(this,GamePreferences.edition(castaway?GamePreferences.CASTAWAY:GamePreferences.LEGACY).library)){showUnpacking();return;}
        File game = launch.folder("game");
        startGame(game, data, castaway, qa);
    }

    private void startGame(File game, File data, boolean castaway, boolean qa) {
        touch.qaTapTiming=qa&&new File(data,"pie-timing").isFile();
        File pieDelay=new File(data,"pie-delay-ms");
        touch.qaPieDelayFile=qa&&pieDelay.isFile()?pieDelay:null;
        try {
            /* A development library pushed into the app's own files (run-as) replaces the packaged
             * one, so Java changes do not need it rebuilt (NativeLibrary.prepare). */
            NativeLibrary.load(this,GamePreferences.edition(castaway?GamePreferences.CASTAWAY:GamePreferences.LEGACY).library);
            String renderer=launch.renderer();
            /* The native renderers (android/render): OpenGL ES by default, Vulkan when chosen (on the system
             * driver, Mesa Turnip or Mesa PanVK, also the player's own driver: PORT_TURNIP_DRIVER and
             * PORT_PANVK_DRIVER). Any other launcher id, including a retired "legacy" string, is OpenGL ES. */
            nativeRenderer("vulkan".equals(renderer)?2
                    :"vulkan-turnip".equals(renderer)||"turnip".equals(renderer)?3
                    :"vulkan-panvk".equals(renderer)||"panvk".equals(renderer)?4
                    :1,
                    getApplicationInfo().nativeLibraryDir,getCacheDir().getAbsolutePath());
        }catch(LinkageError|java.io.IOException failure){launch.failed(failure.getMessage());Launch.openLauncher(this,launch.distribution());finish();return;}
        engineOwner = this; // Includes resource preparation, before a second activity can enter.
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);
        if(android.os.Build.VERSION.SDK_INT>=29)root.setForceDarkAllowed(false);
        SurfaceView surface = new SurfaceView(this);graphicsView=surface;
        surface.getHolder().addCallback(this);
        root.addView(surface, new FrameLayout.LayoutParams(-1, -1));
        loadingView=new LinearLayout(this);loadingView.setOrientation(LinearLayout.VERTICAL);loadingView.setGravity(android.view.Gravity.CENTER);
        loadingView.setBackgroundColor(Color.BLACK);
        android.widget.ProgressBar spinner=new android.widget.ProgressBar(this);loadingView.addView(spinner);
        TextView loadingText=new TextView(this);loadingText.setText(text(R.string.loading));loadingText.setTextColor(Color.WHITE);loadingText.setTextSize(18);loadingText.setGravity(android.view.Gravity.CENTER);
        loadingView.addView(loadingText);root.addView(loadingView,new FrameLayout.LayoutParams(-1,-1));
        setContentView(root);
        hideSystemUi();
        String extenderChoice = castaway ? null : launch.option("ts2_extender");
        String qaExtender = !castaway && qa ? getIntent().getStringExtra("qa_ts2_extender") : null;
        if ("0".equals(qaExtender) || "1".equals(qaExtender)) extenderChoice = qaExtender;
        boolean useExtender = "1".equals(extenderChoice) || "true".equals(extenderChoice);
        if(qa){
            // Explicit QA opt-in verifies the real launcher choice without using player saves.
            if(getIntent().getBooleanExtra("qa_launcher_intro",false))
                android.util.Log.i("Sims2","QA intro uses launcher choice: "+launch.skipIntro());
            else try{android.system.Os.setenv("PORT_SKIP_INTRO",getIntent().getBooleanExtra("qa_skip_intro",true)?"1":"0",true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA skip intro: "+failure);}
            if("0".equals(qaExtender)||"1".equals(qaExtender))try{android.system.Os.setenv("PORT_OPTION_TS2_EXTENDER",qaExtender,true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA TS2 Extender: "+failure);}
            int qaFps=getIntent().getIntExtra("qa_fps",0);
            if(qaFps>=5&&qaFps<=8)try{android.system.Os.setenv("S2_FPS_LIMIT",Integer.toString(qaFps),true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA frame limit: "+failure);}
            /* QA runs choose the interface mode without touching the player's launcher choice. */
            String qaAdaptive=getIntent().getStringExtra("qa_adaptive_ui");
            if("0".equals(qaAdaptive)||"1".equals(qaAdaptive))try{android.system.Os.setenv("PORT_OPTION_ADAPTIVE_UI",qaAdaptive,true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA adaptive interface: "+failure);}
            String qaCasLayout=getIntent().getStringExtra("qa_cas_layout");
            if("0".equals(qaCasLayout)||"1".equals(qaCasLayout))try{android.system.Os.setenv("PORT_OPTION_CAS_LAYOUT",qaCasLayout,true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA CAS layout: "+failure);}
            String qaCasHorplus=getIntent().getStringExtra("qa_cas_horplus");
            if("0".equals(qaCasHorplus)||"1".equals(qaCasHorplus))try{android.system.Os.setenv("PORT_OPTION_CAS_HORPLUS",qaCasHorplus,true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA CAS Hor+: "+failure);}
            /* Guest heap allocation-site tracker (memory.c): read once at guest memory init, so it
             * must be in the environment before nativeStart; release packages cannot use wrap.sh. */
            if(getIntent().getBooleanExtra("qa_heap_track",false))try{android.system.Os.setenv("PORT_HEAP_TRACK","1",true);}
            catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA heap track: "+failure);}
            String qaEnv=getIntent().getStringExtra("qa_env");
            if(qaEnv!=null)for(String pair:qaEnv.split(",")){
                int equals=pair.indexOf('=');
                String name=equals<0?pair.trim():pair.substring(0,equals).trim();
                if(equals<0||!("PORT_WINDOW_COUNTS".equals(name)||"PORT_WINDOW_FASTWALK".equals(name)
                        ||"PORT_WINDOW_SNAPSHOT".equals(name)||"PORT_HEAP_TRACK".equals(name)||"PORT_MEM_DIAG".equals(name))){
                    android.util.Log.w("Sims2","QA env ignored: "+name);continue;
                }
                try{android.system.Os.setenv(name,pair.substring(equals+1).trim(),true);}
                catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","QA env "+name+": "+failure);}
            }
        }
        /* The shared first-start choice is consumed only after a durable original-value snapshot. */
        if(!qa){
            File once=GamePreferences.launcherFlag(this,GamePreferences.MINIMAL_GRAPHICS_ONCE);
            File backup=new File(data,"Documents/"+(castaway?"Electronic Arts/The Sims Castaway Stories":"EA Games/The Sims 2 Legacy")+"/Config/port-graphics-before-minimal.txt");
            if(GamePreferences.armMinimalGraphics(once,backup)){
                try{
                    android.system.Os.setenv("PORT_OPTION_MINIMAL_GRAPHICS","1",true);
                    android.system.Os.setenv("PORT_MINIMAL_GRAPHICS_ONCE",once.getAbsolutePath(),true);
                }catch(android.system.ErrnoException failure){android.util.Log.w("Sims2","minimal graphics: "+failure);}
            }
        }
        SessionLog.begin(this,data);
        if(Launch.qaNoBc(this)){
            String message="QA: BC formats disabled (qa_no_bc)";
            SessionLog.append(new File(data,SessionLog.LOG),message);
            android.util.Log.i("Sims2",message);
        }
        File settings=castaway?data:base;
        String args = TouchLayer.readText(new File(settings, "args.txt")).trim();
        launch.starting();
        NeighborhoodBackup neighborhoodBackup = new NeighborhoodBackup(data, castaway);
        boolean backupEnabled = GamePreferences.backUpNeighborhoods(
                launch.option(GamePreferences.NEIGHBORHOOD_BACKUPS));
        new Thread(()->{
            String[] previousSession = {null};
            boolean[] sessionBegun = {false};
            NeighborhoodBackup.Guard lock = null;
            boolean posted = false;
            String problem = null;
            try{
                checkPreparation();
                GamePreferences.verifyStartup(this, launch);
                checkPreparation();
                GamePreferences.prepareControls(this);
                checkPreparation();
                if (neighborhoodBackup != null) {
                    lock = waitForBackupLock();
                    checkPreparation();
                    neighborhoodBackup.recoverRestore();
                    checkPreparation();
                    if (backupEnabled) {
                        String held = neighborhoodBackup.holdReason(neighborhoodBackup.hasLoadFailure(getFilesDir()));
                        if (held == null) backUpNeighborhoods(neighborhoodBackup, loadingText);
                        else SessionLog.append(new File(data, SessionLog.LOG), "Neighborhood backup held: " + held);
                        Launch.backupNotice(this, neighborhoodBackup);
                    }
                    checkPreparation();
                    java.util.List<NeighborhoodBackup.Manifest> backupGenerations = neighborhoodBackup.generations();
                    neighborhoodGenerations = backupGenerations;
                    checkPreparation();
                    previousSession[0] = neighborhoodBackup.beginSession();
                    sessionBegun[0] = true;
                    neighborhoodSession = neighborhoodBackup;
                }
                checkPreparation();
                if (!castaway) {
                    Sims2PackInstaller.installPending(data, new File(data, SessionLog.LOG));
                    checkPreparation();
                    scanMods(data);
                }
                checkPreparation();
                File resources=GameAssets.prepare(getAssets(),getFilesDir());
                checkPreparation();
                if(castaway&&!new File(resources,GameAssets.CASTAWAY_EXE).isFile())
                    throw new IOException("This build is missing the Castaway Stories runtime (SimsCS.exe).");
                File extender = null;
                ExtenderAssets.Splash loadedSplash = null;
                if(!castaway)try {
                    android.system.Os.setenv("S2_TS2_EXTENDER_ASSETS", "", true);
                    if (useExtender) extender = ExtenderAssets.prepare(this, data);
                    // The native Extender reads the effective loose/ZIP preference.
                    if(!startupCancelled&&useExtender&&!qa&&org.sims2.port.launcher.OriginalTasteCompat.useIntroFallback(this))
                        android.system.Os.unsetenv("PORT_SKIP_INTRO");
                    if (!startupCancelled && extender != null) {
                        android.system.Os.setenv("S2_TS2_EXTENDER_ASSETS", extender.getAbsolutePath(), true);
                        loadedSplash = ExtenderAssets.splash(extender, data);
                    }
                } catch (java.io.IOException | android.system.ErrnoException failure) {
                    android.util.Log.w("Sims2", "TS2 Extender ZIP: " + failure);
                    runOnUiThread(() -> touchNotice("TS2 Extender ZIP: " + failure.getMessage()));
                }
                checkPreparation();
                final ExtenderAssets.Splash splash = loadedSplash;
                final NeighborhoodBackup.Guard startupLock = lock;
                runOnUiThread(()->{
                    boolean engineStarted = false;
                    String startError = null;
                    try {
                        if(startupCancelled||active!=this||isFinishing()||isDestroyed())return;
                        if (splash != null) {
                            android.widget.ImageView image = new android.widget.ImageView(this);
                            image.setImageBitmap(splash.image);
                            image.setScaleType(android.widget.ImageView.ScaleType.FIT_CENTER);
                            int height = loadingView.getHeight();
                            if (height == 0) height = getResources().getDisplayMetrics().heightPixels;
                            loadingView.removeAllViews();
                            loadingView.addView(image, new LinearLayout.LayoutParams(-1, Math.round(height * splash.coverage)));
                        }
                        launch.engineStarting();
                        engineStarted = nativeStart(game.getAbsolutePath(), data.getAbsolutePath(),
                                resources.getAbsolutePath(), args, new File(settings, "verbose").exists());
                        if (engineStarted) {
                            started = true;
                            GalleryHygiene.run(this, galleryProfile);
                            attachGameControls();
                            return; // The process guard is retained until the engine exits.
                        }
                        startError = text(R.string.engine_start_failed);
                    } catch (IOException failure) {
                        startError = text(R.string.engine_start_failed);
                    } finally {
                        if (!engineStarted) {
                            abandonStartup(neighborhoodBackup,startupLock,sessionBegun[0],previousSession[0],startError);
                        }
                    }
                });
                posted = true; // The posted callback now owns the lock.
            }catch(java.io.IOException failure){
                problem = failure.getMessage() == null ? failure.toString() : failure.getMessage();
            } finally {
                if (!posted) cleanupStartup(neighborhoodBackup,lock,sessionBegun[0],previousSession[0],problem);
            }
        },"Port resources").start();
    }

    private void attachGameControls() {
        // surfaceCreated may already have run during the backup.
        SurfaceHolder holder=graphicsView.getHolder();
        if(holder.getSurface().isValid())surfaceCreated(holder);
        root.addView(touch, new FrameLayout.LayoutParams(-1, -1));
        desktop=new DesktopInput(touch,StylusInput.attach(touch));
        gamepad=new GamepadLayer(this,touch);root.addView(gamepad,new FrameLayout.LayoutParams(-1,-1));
        ((android.hardware.input.InputManager)getSystemService(Context.INPUT_SERVICE)).registerInputDeviceListener(gamepad,controlHandler);
        createObjectControls(root);
        root.setOnApplyWindowInsetsListener((view,insets)->{applySafeInsets(insets);return insets;});
        loadingView.bringToFront();
        root.requestApplyInsets();
        boolean focused=resumed&&hasWindowFocus()&&!inputOverlayOpen();
        touch.setBlocked(!focused);
        gamepad.setEnabledInput(focused);
        nativePause(!resumed);
        if(resumed)controlHandler.post(updateControls);
    }

    /** Called only by Port resources, with the loading screen already visible. The other game's
     * quit can take seconds; its process-lifetime guard must stay held until it really exits. */
    private NeighborhoodBackup.Guard waitForBackupLock() throws IOException {
        final long deadline = android.os.SystemClock.elapsedRealtime() + 30_000;
        boolean waiting = false;
        while (true) {
            if (startupCancelled || active != this || isFinishing() || isDestroyed() || Thread.currentThread().isInterrupted())
                throw new java.io.InterruptedIOException("Engine startup cancelled");
            NeighborhoodBackup.Guard lock = NeighborhoodBackup.tryLock(getFilesDir());
            if (lock != null) return lock;
            if (!waiting) {
                android.util.Log.i("Sims2", "Waiting for previous engine: neighborhoods.lock");
                waiting = true;
            }
            long remaining = deadline - android.os.SystemClock.elapsedRealtime();
            if (remaining <= 0) {
                android.util.Log.w("Sims2", "Timed out waiting for previous engine: neighborhoods.lock");
                throw new IOException(text(R.string.engine_start_failed));
            }
            try { Thread.sleep(Math.min(100, remaining)); }
            catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                throw new java.io.InterruptedIOException("Engine startup interrupted");
            }
        }
    }

    private void reportStartupFailure(String error) {
        launch.failed(error);
        runOnUiThread(()->{
            if(active!=this||isFinishing()||isDestroyed())return;
            new android.app.AlertDialog.Builder(this).setTitle(R.string.engine_start_failed).setMessage(error)
                    .setPositiveButton(android.R.string.ok,(dialog,which)->{Launch.openLauncher(this,launch.distribution());finish();})
                    .setOnCancelListener(dialog->{Launch.openLauncher(this,launch.distribution());finish();}).show();
        });
    }

    private void abandonStartup(NeighborhoodBackup backup,NeighborhoodBackup.Guard lock,
            boolean begun,String previous,String error) {
        new Thread(()->cleanupStartup(backup,lock,begun,previous,error),"Cancel startup").start();
    }

    private void cleanupStartup(NeighborhoodBackup backup,NeighborhoodBackup.Guard lock,
            boolean begun,String previous,String error) {
        try {
            if (begun) backup.abandonSession(previous);
        } catch (IOException | RuntimeException failure) {
            android.util.Log.w("Sims2","Cannot abandon backup session",failure);
        } finally {
            closeBackupLock(lock);
            launch.engineStopped();
            runOnUiThread(this::releaseStartup);
        }
        if (!startupCancelled && error != null) reportStartupFailure(error);
    }

    private static void closeBackupLock(NeighborhoodBackup.Guard lock) {
        if (lock == null) return;
        try { lock.close(); }
        catch (IOException failure) { android.util.Log.w("Sims2", "Neighborhood lock", failure); }
    }

    private void backUpNeighborhoods(NeighborhoodBackup backup, TextView loadingText) {
        final long start = android.os.SystemClock.elapsedRealtime();
        NeighborhoodBackup.Progress progress = new NeighborhoodBackup.Progress();
        int[] lastPercent = {-1};
        runOnUiThread(() -> loadingText.setText(text(R.string.neighborhood_backup_progress, 0)));
        String status;
        try {
            synchronized(this){
                if(startupCancelled)return;
                backupWorker=Thread.currentThread();
            }
            status = backup.mirror(30_000, progress, () -> {
                int percent = progress.planned == 0 ? 100 : (int) (100.0 * progress.copied / progress.planned);
                if (percent == lastPercent[0]) return;
                lastPercent[0] = percent;
                runOnUiThread(() -> loadingText.setText(text(R.string.neighborhood_backup_progress, percent)));
            }).name();
        } catch (java.io.InterruptedIOException interrupted) {
            status = "partial (resumes next start)";
        } catch (IOException | SecurityException failure) {
            status = "skipped: " + failure;
        } finally {
            // Back can also arrive during the initial scan, before progress.
            // End the interruptible region before rollback and guard release.
            synchronized(this){backupWorker=null;}
            Thread.interrupted();
            runOnUiThread(() -> loadingText.setText(text(R.string.loading)));
        }
        android.util.Log.i("Sims2", "Neighborhood backup " + status + ", "
                + progress.copied + " bytes copied of " + progress.planned + " planned in "
                + (android.os.SystemClock.elapsedRealtime() - start) + " ms");
    }

    private final GameAlert gameAlert = new GameAlert();
    public final void nativeGameAlert(String edition, byte[] text, boolean fatal) {
        gameAlert.receive(this, launch, edition, text, fatal);
    }

    protected final void nativeExited(int code){
        if (launch != null) launch.engineStopped();
        NeighborhoodBackup session = neighborhoodSession;
        if (code == 0 && session != null) {
            try {
                if (session.hasLoadFailure(getFilesDir())) NeighborhoodRecovery.clear(this);
                session.finishSession();
            } catch (IOException | RuntimeException failure) {
                android.util.Log.w("Sims2", "Cannot mark neighborhood session clean", failure);
            }
        }
        boolean castaway=isCastaway();
        if(castaway&&code==77)launch.failed(text(R.string.castaway_engine_missing));
        else if(code==65||code==66||(castaway&&code==67))launch.failed(text(R.string.engine_start_failed));
        else if(code==67)launch.failed(text(R.string.image_mismatch));
        else if(code==68){
            NeighborhoodRecovery.record(this,new File(base,(castaway?"castaway-":"")+userdataName(getIntent().getStringExtra("userdata"))),nativeNeighborhoodFailure());
            launch.failed(text(R.string.neighborhood_load_failed));
        }
        gameAlert.onExit(launch);
        launch.exiting(code,null);
        if((code>=65&&code<=68)||(castaway&&code==77))Launch.openLauncher(this,launch.distribution());
    }

    private boolean ownsInput(){return active==this||active==null;}
    private void submitScale(){
        if(active!=this||desiredScale==lastSubmittedScale)return;
        if(!GamePreferences.uiScaleChoice(desiredScale)){
            desiredScale=GamePreferences.uiScaleChoice();if(desiredScale==0)desiredScale=nativeTouchUiScale();
            if(scaleControl!=null)scaleControl.setProgress(desiredScale-100);
            if(scaleStatus!=null)scaleStatus.setText(text(R.string.scale_value,desiredScale));
            lastSubmittedScale=desiredScale;
            return;
        }
        lastSubmittedScale=desiredScale;
        scaleRequested=true;
        if(!nativeTouchSetUiScale(desiredScale))touchNotice(text(R.string.scale_busy));
    }
    private void showTimeHint(){
        if(active!=this||!started||!firstFrame||!hasWindowFocus()||settingsDialog!=null||nativeTouchContext()!=TouchLayer.LIVE
                ||inputOverlayOpen()||textSerial!=0
                ||!GamePreferences.uiSwipeControls()||GamePreferences.timeHintShown())return;
        AlertDialog.Builder builder=new AlertDialog.Builder(this,R.style.PortDialog);
        TextView help=new TextView(builder.getContext());help.setText(text(R.string.time_swipe_hint));help.setTextColor(Color.BLACK);
        int padding=Math.round(20*getResources().getDisplayMetrics().density);help.setPadding(padding,padding,padding,padding);
        settingsDialog=builder.setTitle(text(R.string.time_controls)).setView(help).setPositiveButton(text(R.string.done),null).create();
        settingsDialog.setOnDismissListener(d->{
            settingsDialog=null;
            if(active==this){touch.setBlocked(!hasWindowFocus());hideSystemUi();if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus());}
        });
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);refreshObjectControls();
        settingsDialog.show();GamePreferences.markTimeHintShown();
    }
    /* Downloads holds a package while the game uses its 800x600 interface layouts (a large interface
       scale): interface mods made for the regular layouts do not apply then, so the player learns once
       how to get them. The scan runs off the UI thread. */
    private DamagedPackageNotice damagedPackageNotice;
    private void showDamagedPackages(){
        if(damagedPackageNotice==null||active!=this||!started||!firstFrame||!hasWindowFocus()||settingsDialog!=null
                ||inputOverlayOpen()||textSerial!=0||(nativeTouchContext()&(TouchLayer.LOADING|TouchLayer.MODAL))!=0)return;
        DamagedPackageNotice.Notice notice=damagedPackageNotice.poll();
        if(notice==null)return;
        AlertDialog.Builder builder=new AlertDialog.Builder(this,R.style.PortDialog);
        TextView help=new TextView(builder.getContext());
        help.setText(notice.message(text(R.string.damaged_packages_text,notice.count,galleryProfile.getName())));help.setTextColor(Color.BLACK);
        int padding=Math.round(20*getResources().getDisplayMetrics().density);help.setPadding(padding,padding,padding,padding);
        android.widget.ScrollView scroll=new android.widget.ScrollView(builder.getContext());scroll.addView(help);
        settingsDialog=builder.setTitle(text(R.string.damaged_packages_title))
                .setView(scroll).setPositiveButton(text(R.string.done),null).create();
        settingsDialog.setOnDismissListener(d->{
            settingsDialog=null;
            if(active==this){touch.setBlocked(!hasWindowFocus());hideSystemUi();if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus());}
        });
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);refreshObjectControls();
        settingsDialog.show();damagedPackageNotice.markShown(notice);
    }
    private volatile boolean modsPresent;
    private void scanMods(File data){
        File downloads=new File(data,"Documents/EA Games/The Sims 2 Legacy/Downloads");
        new Thread(()->modsPresent=hasPackage(downloads,0),"Mods scan").start();
    }
    static boolean hasPackage(File folder,int depth){
        File[] files=folder.listFiles();
        if(files==null||depth>8)return false;
        for(File file:files){
            if(file.isDirectory()?hasPackage(file,depth+1):file.getName().toLowerCase(java.util.Locale.ROOT).endsWith(".package"))return true;
        }
        return false;
    }
    private void showModsHint(){
        if(!modsPresent||active!=this||!started||!firstFrame||!hasWindowFocus()||settingsDialog!=null
                ||inputOverlayOpen()||textSerial!=0||nativeUiLayoutSet()!=1||GamePreferences.modsHintShown())return;
        AlertDialog.Builder builder=new AlertDialog.Builder(this,R.style.PortDialog);
        TextView help=new TextView(builder.getContext());help.setText(text(R.string.mods_ui_hint));help.setTextColor(Color.BLACK);
        int padding=Math.round(20*getResources().getDisplayMetrics().density);help.setPadding(padding,padding,padding,padding);
        settingsDialog=builder.setTitle(text(R.string.mods_ui_title)).setView(help).setPositiveButton(text(R.string.done),null).create();
        settingsDialog.setOnDismissListener(d->{
            settingsDialog=null;
            if(active==this){touch.setBlocked(!hasWindowFocus());hideSystemUi();if(gamepad!=null)gamepad.setEnabledInput(hasWindowFocus());}
        });
        touch.setBlocked(true);if(gamepad!=null)gamepad.setEnabledInput(false);refreshObjectControls();
        settingsDialog.show();GamePreferences.markModsHintShown();
    }
    private void showUnpacking(){
        launch.starting();
        LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(android.view.Gravity.CENTER);box.setBackgroundColor(Color.BLACK);
        TextView title=new TextView(this);title.setText(text(R.string.unpacking_engine));title.setTextColor(Color.WHITE);
        title.setTextSize(18);title.setGravity(android.view.Gravity.CENTER);box.addView(title);
        android.widget.ProgressBar bar=new android.widget.ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);
        bar.setMax(1000);
        box.addView(bar,new LinearLayout.LayoutParams(Math.round(320*getResources().getDisplayMetrics().density),-2));
        setContentView(box);hideSystemUi();
        box.post(new Runnable(){public void run(){
            long[] done=NativeLibrary.progress();
            if(done!=null)bar.setProgress((int)(1000*done[0]/done[1]));
            if(!isFinishing()&&!isDestroyed())box.postDelayed(this,100);
        }});
        new Thread(()->{
            // Serialize preparation across edition processes, including old combined APKs.
            try(java.io.RandomAccessFile lock=new java.io.RandomAccessFile(new File(getFilesDir(),"native.lock"),"rw");
                    java.nio.channels.FileLock held=lock.getChannel().lock()){
                NativeLibrary.prepare(this,GamePreferences.edition(isCastaway()?GamePreferences.CASTAWAY:GamePreferences.LEGACY).library);
                runOnUiThread(()->{if(!isFinishing()&&!isDestroyed())recreate();});
            }catch(java.io.IOException|RuntimeException|LinkageError failure){
                android.util.Log.e("Sims2","engine unpack failed",failure);
                runOnUiThread(()->{
                    if(isFinishing()||isDestroyed())return;
                    launch.failed(String.valueOf(failure.getMessage()));Launch.openLauncher(this,launch.distribution());finish();
                });
            }
        },"Engine unpack").start();
    }
    private void showFloorHint(){
        if(GamePreferences.floorHintShown()||!firstFrame||!hasWindowFocus()||inputOverlayOpen()||textSerial!=0)return;
        int mode=nativeTouchContext();
        if((mode==TouchLayer.LIVE||mode==TouchLayer.BUY||mode==TouchLayer.BUILD)&&nativeTouchFloorButtonUsed()){
            touchNotice(text(R.string.floor_swipe_hint));
            GamePreferences.markFloorHintShown();
        }
    }
    /** Neither how to pick up a placed decoration nor that it can be removed shows in the game's own panel. */
    private void showDecorationHint(){
        if(!firstFrame||!hasWindowFocus()||inputOverlayOpen()||textSerial!=0||touch.decoration()!=TouchLayer.DECORATION_HAND)return;
        if(GamePreferences.takeDecorationHint(getIntent().hasExtra("userdata")))touchNotice(text(R.string.decoration_hint));
    }
    private void showTouchSettings(){
        if(active!=this||!started||inputOverlayOpen()||textSerial!=0)return;
        touch.setBlocked(true);
        int savedScale=GamePreferences.uiScaleChoice();
        desiredScale=Math.max(100,Math.min(300,savedScale>0?savedScale:nativeTouchUiScale()));lastSubmittedScale=desiredScale;scaleRequested=false;
        AlertDialog.Builder builder=new AlertDialog.Builder(this,R.style.PortDialog);
        Context dialogContext=builder.getContext();
        LinearLayout content=new LinearLayout(dialogContext);content.setOrientation(LinearLayout.VERTICAL);
        int padding=Math.round(20*getResources().getDisplayMetrics().density);content.setPadding(padding,padding,padding,padding);
        scaleStatus=new TextView(dialogContext);scaleStatus.setTextColor(Color.BLACK);scaleStatus.setText(text(R.string.scale_value,desiredScale));content.addView(scaleStatus);
        SeekBar scale=new SeekBar(dialogContext);scaleControl=scale;scale.setMax(200);scale.setProgress(desiredScale-100);content.addView(scale);
        scale.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar b,int p,boolean user){desiredScale=p+100;scaleStatus.setText(text(R.string.scale_value,desiredScale));}
            public void onStartTrackingTouch(SeekBar b){lastSubmittedScale=-1;}
            public void onStopTrackingTouch(SeekBar b){submitScale();}
        });
        TextView help=new TextView(dialogContext);help.setTextColor(Color.BLACK);help.setText(text(R.string.gestures_help));
        TouchControlSettings.append(dialogContext,content,touch,()->{stopHeightRepeat();refreshObjectControls();});
        TextView restart=new TextView(dialogContext);restart.setTextColor(Color.BLACK);restart.setText(text(R.string.port_settings_restart));content.addView(restart);
        java.util.List<NeighborhoodBackup.Manifest> generations = neighborhoodGenerations;
        String backupSummary = text(R.string.neighborhood_backup_unavailable);
        if (!generations.isEmpty()) {
            java.util.Locale locale = strings.getResources().getConfiguration().getLocales().get(0);
            java.text.DateFormat dateTime = java.text.DateFormat.getDateTimeInstance(
                    java.text.DateFormat.SHORT, java.text.DateFormat.SHORT, locale);
            StringBuilder details = new StringBuilder();
            for (NeighborhoodBackup.Manifest generation : generations) {
                details.append("\n").append(text(R.string.neighborhood_backup_generation,
                        dateTime.format(new java.util.Date(generation.time)),
                        android.text.format.Formatter.formatFileSize(strings, generation.bytes)));
            }
            backupSummary = text(R.string.neighborhood_backup_count, generations.size()) + details;
        }
        org.sims2.port.launcher.PortOptions.append(this,content,launch,backupSummary);
        content.addView(help);
        Button cheatsButton=new Button(dialogContext);cheatsButton.setText(text(R.string.cheat_title));
        cheatsButton.setOnClickListener(v->{settingsDialog.dismiss();controlHandler.post(()->touchCheatsRequested());});content.addView(cheatsButton);
        ScrollView scroll=new ScrollView(dialogContext);scroll.addView(content);
        settingsDialog=builder.setTitle(text(R.string.interface_settings)).setView(scroll).setPositiveButton(text(R.string.close),null).create();
        settingsDialog.setOnDismissListener(d->{
            submitScale();
            if(active==this&&scaleRequested){
                int applied=nativeTouchUiScale();
                if(applied!=desiredScale)touchNotice(text(R.string.scale_pending,desiredScale,applied));
            }
            settingsDialog=null;scaleStatus=null;scaleControl=null;
            if(active==this){touch.setBlocked(!hasWindowFocus());hideSystemUi();}
        });
        settingsDialog.show();
        if(android.os.Build.VERSION.SDK_INT>=29)settingsDialog.getWindow().getDecorView().setForceDarkAllowed(false);
    }
    private void controlOption(LinearLayout content,int label,boolean enabled,java.util.function.Consumer<Boolean> change){
        android.widget.CheckBox box=new android.widget.CheckBox(content.getContext());
        box.setText(text(label));box.setTextColor(Color.BLACK);box.setChecked(enabled);content.addView(box);
        box.setOnCheckedChangeListener((button,checked)->change.accept(checked));
    }
    private void showTextEditor(float x,float y){
        if(active!=this||!started||inputOverlayOpen()||textSerial!=0)return;
        // Read fences the completed UI click and captures this field's full value and identity.
        byte[] original=nativeTouchReadText(x,y);if(original==null)return;
        textDraft=new String(original,StandardCharsets.UTF_8);
        touch.setBlocked(true);
        AlertDialog.Builder builder=new AlertDialog.Builder(this,R.style.PortDialog);
        textEditor=new EditText(builder.getContext());FieldEditor.prepare(textEditor,nativeTextLimit(),textDraft);
        textDialog=builder.setTitle(text(R.string.edit_text)).setView(textEditor)
                .setPositiveButton(text(R.string.done),null).setNegativeButton(text(R.string.cancel),(d,w)->cancelTextSession()).create();
        textDialog.setOnShowListener(d->{
            textDialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
                if(textSerial!=0||active!=this)return;
                textDraft=textEditor.getText().toString();byte[] bytes=FieldEditor.bytes(textDraft);
                if(bytes==null){textEditor.setError(text(R.string.invalid_text));return;}
                handleTextReceipt(nativeTouchReplaceText(bytes));
            });
            textEditor.setOnEditorActionListener((v,action,event)->{
                if(action!=EditorInfo.IME_ACTION_DONE)return false;
                if(textDialog!=null)textDialog.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
                return true;
            });
            final EditText editor=textEditor;
            editor.requestFocus();editor.post(()->{
                if(active==this&&textDialog!=null&&textEditor==editor)
                    ((InputMethodManager)getSystemService(Context.INPUT_METHOD_SERVICE)).showSoftInput(editor,InputMethodManager.SHOW_IMPLICIT);
            });
        });
        textDialog.setOnDismissListener(d->{
            if(textEditor!=null)textDraft=textEditor.getText().toString();if(ownsInput())nativeTouchCancelText();
            textDialog=null;textEditor=null;
            if(active==this){touch.setBlocked(!hasWindowFocus());hideSystemUi();}
        });
        textDialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING|WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
        textDialog.show();
        if(android.os.Build.VERSION.SDK_INT>=29)textDialog.getWindow().getDecorView().setForceDarkAllowed(false);
    }
    private void handleTextReceipt(long receipt){
        int status=(int)receipt&255,serial=(int)(receipt>>>32);
        if(textSerial!=0&&serial!=textSerial)return;
        if(status==1){textSerial=serial;if(textDialog!=null)textDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);return;}
        textSerial=0;
        if(status==2||status==3){if(textDialog!=null)textDialog.dismiss();return;}
        String reason=status==4?text(R.string.field_changed):status==5?text(R.string.text_cancelled):status==6?text(R.string.text_busy):text(R.string.text_unknown);
        if(textEditor!=null)textEditor.setError(reason);else touchNotice(reason);
        if(textDialog!=null)textDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
    }
    private void cancelTextSession(){
        if(textEditor!=null)textDraft=textEditor.getText().toString();
        if(started&&ownsInput())nativeTouchCancelText();
        // An already STARTED command is polled by its original serial, never repeated.
    }
    private void hideSystemUi(){
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|View.SYSTEM_UI_FLAG_LAYOUT_STABLE|View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN);
        if(android.os.Build.VERSION.SDK_INT>=30){android.view.WindowInsetsController c=getWindow().getInsetsController();if(c!=null){c.hide(android.view.WindowInsets.Type.systemBars());c.setSystemBarsBehavior(android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);}}
    }
    @Override public void onWindowFocusChanged(boolean hasFocus){
        super.onWindowFocusChanged(hasFocus);
        updateFpsOverlay();
        if(!hasFocus&&started&&ownsInput()&&touch!=null)touch.cancelDrawing();
        if(!hasFocus){closeTargetMenu();releaseBuildButtons();}
        if(gamepad!=null)gamepad.setEnabledInput(hasFocus&&active==this&&!inputOverlayOpen());
        if(active!=this&&active!=null){if(touch!=null)touch.releaseLocal();return;}
        // releaseLocal permanently retires a layer. Keep it unattached and
        // reusable while the preparation screen owns focus.
        if(started&&touch!=null)touch.setBlocked(!hasFocus||inputOverlayOpen());
        if(hasFocus&&active==this)hideSystemUi();
    }
    @Override public void onBackPressed(){
        if(!started){
            synchronized(this){
                startupCancelled=true;
                if(backupWorker!=null)backupWorker.interrupt();
            }
            if(engineOwner!=this && launch!=null)Launch.openLauncher(this,launch.distribution());
            else android.util.Log.i("Sims2","Back cancelled engine preparation");
            finish();
            return;
        }
        if(targetMenu!=null){closeTargetMenu();return;}if(toolMenu!=null){closeToolMenu();return;}if(active==this&&cheatUi()){nativeCheatsCancel();if(cheatDialog!=null)cheatDialog.dismiss();return;}if(active==this)touch.back();hideSystemUi();}
    @Override public void surfaceCreated(SurfaceHolder holder){
        if(!started||active!=this)return;Surface surface=holder.getSurface();
        if(android.os.Build.VERSION.SDK_INT>=30)surface.setFrameRate(preferredRefreshRate,Surface.FRAME_RATE_COMPATIBILITY_DEFAULT);
        nativeSurface(surface);
    }
    @Override public void surfaceChanged(SurfaceHolder holder,int format,int w,int h){if(started&&ownsInput()&&touch!=null){closeTargetMenu();touch.releaseAll();}}
    @Override public void surfaceDestroyed(SurfaceHolder holder){if(started&&ownsInput()){closeTargetMenu();cancelTextSession();if(touch!=null)touch.releaseAll();nativeSurface(null);}}
    private void trimControls(){
        if(!started||!ownsInput())return;
        stopHeightRepeat();closeTargetMenu();cancelTextSession();
        if(touch!=null)touch.releaseAll();if(gamepad!=null)gamepad.release();
        nativeLowMemory();
    }
    @Override public void onLowMemory(){trimControls();super.onLowMemory();}
    @Override public void onTrimMemory(int level){
        if(level>=android.content.ComponentCallbacks2.TRIM_MEMORY_RUNNING_LOW)trimControls();super.onTrimMemory(level);
    }
    @Override protected void onPause(){
        resumed=false;
        if(started&&ownsInput()&&touch!=null)touch.cancelDrawing();
        if(started&&!isCastaway())nativePreviewContact(false);
        releaseBuildButtons();stopHeightRepeat();
        controlHandler.removeCallbacks(updateControls);
        stopFpsOverlay();
        closeTargetMenu();
        if(gamepad!=null)gamepad.setEnabledInput(false);
        if(started){if(ownsInput()){nativeCheatsCancel();cancelTextSession();touch.releaseAll();nativePause(true);}else touch.releaseLocal();}
        if (started && neighborhoodSession != null) GalleryHygiene.run(this, galleryProfile);
        super.onPause();
    }
    @Override public void onUserInteraction(){
        super.onUserInteraction();
        // Android also calls this for generic motion and system keys (including HOME).
        // Only the classified player dispatch below can invalidate a completed save.
        if(started&&ownsInput()&&!neighborhoodFrameworkEvent.equals(neighborhoodLastIgnoredEvent)){
            neighborhoodLastIgnoredEvent=neighborhoodFrameworkEvent;
            android.util.Log.i("Sims2","Neighborhood framework callback (no save invalidation): "+neighborhoodFrameworkEvent);
            if("outside input dispatch".equals(neighborhoodFrameworkEvent))
                android.util.Log.i("Sims2","Neighborhood framework callback caller",new Throwable("onUserInteraction outside player dispatch"));
        }
    }
    private boolean surfaceDown(android.view.MotionEvent event){
        if(root==null||inputOverlayOpen())return false;
        int x=(int)event.getRawX(),y=(int)event.getRawY();
        android.graphics.Rect bounds=new android.graphics.Rect();
        for(int i=root.getChildCount()-1;i>=0;i--){
            android.view.View child=root.getChildAt(i);
            if(child==gamepad)continue;
            if(child.getVisibility()==android.view.View.VISIBLE&&child.getGlobalVisibleRect(bounds)&&bounds.contains(x,y))
                return child==touch;
        }
        return false;
    }
    private void neighborhoodPlayerInput(String source){
        if(started&&firstFrame&&ownsInput()&&hasWindowFocus()&&neighborhoodSession!=null
                &&!nativeNeighborhoodInput(source))throw new IllegalStateException("Cannot rearm neighborhood session");
    }
    @Override protected void onStop(){
        // Native serializes the save check and marker with writes; later writes rearm running.
        boolean check=started&&firstFrame&&ownsInput()&&neighborhoodSession!=null;
        android.util.Log.i("Sims2","Neighborhood onStop: started="+started+" owner="+ownsInput()
                +" session="+(neighborhoodSession!=null)+" castaway="+isCastaway());
        if(check)android.util.Log.i("Sims2","Neighborhood onStop clean="+nativeNeighborhoodBackground());
        super.onStop();
    }
    @Override protected void onResume(){
        super.onResume();resumed=true;hideSystemUi();
        if(started&&firstFrame&&ownsInput()&&neighborhoodSession!=null
                &&!nativeNeighborhoodActive(false))throw new IllegalStateException("Cannot rearm neighborhood session");
        updateFpsOverlay();
        if(gamepad!=null)gamepad.setEnabledInput(active==this&&hasWindowFocus()&&!inputOverlayOpen());
        if(started&&active==this){nativeTouchCameraContact(false);nativePause(false);controlHandler.removeCallbacks(updateControls);controlHandler.post(updateControls);}
    }
    @Override protected void onDestroy(){
        if(!started)startupCancelled=true;
        if(damagedPackageNotice!=null)damagedPackageNotice.close();
        releaseBuildButtons();stopHeightRepeat();
        controlHandler.removeCallbacks(updateControls);
        stopFpsOverlay();
        closeTargetMenu();
        if(cheatDialog!=null){AlertDialog previous=cheatDialog;cheatDialog=null;previous.dismiss();}
        if(gamepad!=null){gamepad.release();((android.hardware.input.InputManager)getSystemService(Context.INPUT_SERVICE)).unregisterInputDeviceListener(gamepad);}
        if(touch!=null){if(started&&ownsInput()){nativeCheatsCancel();cancelTextSession();touch.releaseAll();}else touch.releaseLocal();}
        if(active==this)active=null;super.onDestroy();
    }
    @Override public boolean dispatchKeyEvent(android.view.KeyEvent event){
        String previous=neighborhoodFrameworkEvent;
        neighborhoodFrameworkEvent="key action="+event.getAction()+" code="+event.getKeyCode()
                +" source="+event.getSource()+" device="+event.getDeviceId()+" system="+event.isSystem();
        try{
            if(event.getAction()==android.view.KeyEvent.ACTION_DOWN&&!event.isCanceled()
                    &&event.getRepeatCount()==0&&!event.isSystem())neighborhoodPlayerInput(neighborhoodFrameworkEvent);
            if(targetMenu!=null&&targetMenu.handlePadKey(event))return true;
            if(started&&active==this&&hasWindowFocus()){
                if(gamepad!=null&&gamepad.key(event))return true;
                if(desktop!=null&&!inputOverlayOpen()&&toolMenu==null&&desktop.key(event))return true;
            }
            return super.dispatchKeyEvent(event);
        }finally{neighborhoodFrameworkEvent=previous;}
    }
    @Override public boolean dispatchGenericMotionEvent(android.view.MotionEvent event){
        // A touchpad can finish its mouse contact with hover-exit and no final UP.
        // Clear its preview gate too, while an actual finger stream keeps ownership.
        if(started&&active==this&&!isCastaway()&&touch!=null&&!touch.fingerOwnsCursor()
                &&event.getActionMasked()==android.view.MotionEvent.ACTION_HOVER_EXIT
                &&event.isFromSource(android.view.InputDevice.SOURCE_MOUSE)
                &&!event.isFromSource(android.view.InputDevice.SOURCE_STYLUS)
                &&(event.getButtonState()&7)==0)nativePreviewContact(false);
        String previous=neighborhoodFrameworkEvent;
        neighborhoodFrameworkEvent="generic action="+event.getActionMasked()+" source="+event.getSource()+" device="+event.getDeviceId();
        try{return started&&active==this&&hasWindowFocus()&&gamepad!=null&&gamepad.motion(event)||super.dispatchGenericMotionEvent(event);}
        finally{neighborhoodFrameworkEvent=previous;}
    }
    @Override public boolean dispatchTouchEvent(android.view.MotionEvent event){
        // Observe contact before gesture recognition; leave event delivery unchanged.
        if(started&&!isCastaway()){
            int action=event.getActionMasked();
            if(action==android.view.MotionEvent.ACTION_DOWN||action==android.view.MotionEvent.ACTION_POINTER_DOWN)
                nativePreviewContact(true);
            else if(action==android.view.MotionEvent.ACTION_UP||action==android.view.MotionEvent.ACTION_CANCEL)
                nativePreviewContact(false);
        }
        String previous=neighborhoodFrameworkEvent;
        neighborhoodFrameworkEvent="touch action="+event.getActionMasked()+" source="+event.getSource()+" device="+event.getDeviceId();
        try{
            if(event.getActionMasked()==android.view.MotionEvent.ACTION_DOWN
                    &&(event.isFromSource(android.view.InputDevice.SOURCE_TOUCHSCREEN)
                        ||event.isFromSource(android.view.InputDevice.SOURCE_STYLUS)
                        ||event.isFromSource(android.view.InputDevice.SOURCE_MOUSE))){
                String source=neighborhoodFrameworkEvent;
                // The save marker takes the machine lock. A rapid Castaway
                // DOWN waiting behind a drawing point must still admit a
                // second finger before the guest resumes. Keep the marker
                // with that DOWN, before its first accepted input.
                boolean finger=event.isFromSource(android.view.InputDevice.SOURCE_TOUCHSCREEN)
                        &&!event.isFromSource(android.view.InputDevice.SOURCE_MOUSE)
                        &&!event.isFromSource(android.view.InputDevice.SOURCE_STYLUS)
                        &&event.getToolType(0)==android.view.MotionEvent.TOOL_TYPE_FINGER;
                // The stylus, desktop router and controls above the surface can
                // act before TouchLayer, including on DOWN itself.
                if(!isCastaway()||!finger||touch==null||!touch.drawingBusy()||!surfaceDown(event)
                        ||!touch.deferDrawingSave(()->neighborhoodPlayerInput(source)))
                    neighborhoodPlayerInput(source);
            }
            if(gamepad!=null)gamepad.hidePointer();
            try{return super.dispatchTouchEvent(event);}
            finally{if(touch!=null)touch.finishDrawingSave();}
        }finally{neighborhoodFrameworkEvent=previous;}
    }
}
