package org.sims2.port;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Handler;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.widget.*;
import org.sims2.port.launcher.Launch;

/** NativeActivity owner for the same TouchLayer, gamepad, mouse and pen policy. */
final class StoriesControls implements GameInput.Backend {
    private final Activity activity;
    private final Launch launch;
    private final FrameLayout root;
    private final TouchLayer touch;
    private final TouchHud hud;
    private final GamepadLayer gamepad;
    private final DesktopInput desktop;
    private final Handler handler=new Handler(android.os.Looper.getMainLooper());
    private final PopupWindow popup;
    private boolean running,dialog,closed;
    private CheatDialog cheats;
    private AlertDialog textEditor;
    private CheckBox testingCheats;
    private BuildButtons buildButtons;
    private final Button toolsButton;
    private FrameLayout toolWheel;
    private int toolContext;
    private long toolSize,toolEpoch;
    private final android.hardware.input.InputManager inputManager;
    private org.sims2.port.launcher.FpsOverlay fps;
    private String fpsMode;
    private android.graphics.Rect safe=new android.graphics.Rect();
    private final CameraDrag cameraDrag=new CameraDrag(new CameraDrag.Owner(){
        public long epoch(){return StoriesInput.nativeTouchLayoutEpoch();}
        public int hit(float x,float y){return StoriesInput.nativeTouchHitKind(x,y);}
        public boolean pan(float x,float y,float nx,float ny){return StoriesInput.nativeTouchPan(x,y,nx,ny);}
        public boolean orbit(float yaw,float pitch){return StoriesInput.nativeTouchCamera(0,0,yaw,0,pitch);}
    });
    private final Runnable tick=new Runnable(){public void run(){
        if(!running)return;
        int context=nativeTouchContext();touch.syncContext(context);touch.syncToolToken(nativeTouchToolToken());touch.pollCommands();
        buildButtons.refresh(!dialog&&touch.buildMode(context));
        hud.refresh();
        if(toolWheel!=null&&!toolScope())closeToolWheel();
        boolean tools=!dialog&&GamePreferences.showGameTools()&&(context==TouchLayer.BUY||context==TouchLayer.BUILD);
        if((toolsButton.getVisibility()==View.VISIBLE)!=tools)toolsButton.setVisibility(tools?View.VISIBLE:View.GONE);
        if((context==TouchLayer.LIVE||context==TouchLayer.BUY||context==TouchLayer.BUILD)&&!dialog&&activity.hasWindowFocus()
                &&!GamePreferences.floorHintShown()&&nativeTouchFloorButtonUsed()){
            touchNotice(text(R.string.floor_swipe_hint));GamePreferences.markFloorHintShown();
        }
        if(testingCheats!=null){
            boolean visible=!dialog&&context==TouchLayer.LIVE&&nativeTestingCheats();
            testingCheats.setVisibility(visible?View.VISIBLE:View.GONE);
            if(!visible&&testingCheats.isChecked())testingCheats.setChecked(false);
        }
        handler.postDelayed(this,32);
    }};
    StoriesControls(Activity activity,Launch launch){
        this.activity=activity;this.launch=launch;
        root=new FrameLayout(activity);root.setBackgroundColor(Color.TRANSPARENT);
        touch=new TouchLayer(activity,true);root.addView(touch,new FrameLayout.LayoutParams(-1,-1));
        StylusInput pen=StylusInput.attach(touch);desktop=new DesktopInput(touch,pen);
        gamepad=new GamepadLayer(activity,touch);root.addView(gamepad,new FrameLayout.LayoutParams(-1,-1));
        inputManager=(android.hardware.input.InputManager)activity.getSystemService(android.content.Context.INPUT_SERVICE);
        if(inputManager!=null)inputManager.registerInputDeviceListener(gamepad,handler);
        float density=activity.getResources().getDisplayMetrics().density;
        hud=new TouchHud(activity,root,touch,new TouchHud.Owner(){
            public boolean allowed(){return running&&!dialog;}
            public boolean focused(){return StoriesControls.this.activity.hasWindowFocus();}
            public void settings(){touchSettingsRequested();}
        });
        buildButtons=new BuildButtons(activity,()->running&&!dialog);
        FrameLayout.LayoutParams buildAt=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.LEFT);
        buildAt.leftMargin=buildAt.topMargin=Math.round(8*density);root.addView(buildButtons,buildAt);
        toolsButton=hud.button(R.string.tools_menu,"…");toolsButton.setContentDescription(text(R.string.tools_menu));toolsButton.setVisibility(View.GONE);
        FrameLayout.LayoutParams toolsAt=new FrameLayout.LayoutParams(Math.round(52*density),Math.round(48*density),Gravity.RIGHT|Gravity.BOTTOM);
        toolsAt.rightMargin=toolsAt.bottomMargin=Math.round(8*density);root.addView(toolsButton,toolsAt);
        toolsButton.setOnClickListener(v->showToolWheel());
        testingCheats=new CheckBox(activity);testingCheats.setText("testingcheats");testingCheats.setTextColor(Color.WHITE);
        testingCheats.setVisibility(View.GONE);testingCheats.setOnCheckedChangeListener((view,checked)->touch.testingCheats(checked));
        FrameLayout.LayoutParams developerAt=new FrameLayout.LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.RIGHT);
        developerAt.rightMargin=developerAt.bottomMargin=(int)(8*density);root.addView(testingCheats,developerAt);
        root.setOnApplyWindowInsetsListener((view,insets)->{
            android.graphics.Rect next=SafeInsets.read(insets);
            if(!next.equals(safe)){
                safe=next;cameraDrag.cancel();if(GameInput.attached(this))touch.releaseAll();
                hud.place(safe);
                toolsAt.rightMargin=safe.right+Math.round(8*density);toolsAt.bottomMargin=safe.bottom+Math.round(8*density);toolsButton.setLayoutParams(toolsAt);
                buildAt.leftMargin=safe.left+Math.round(8*density);buildAt.topMargin=safe.top+Math.round(8*density);buildButtons.setLayoutParams(buildAt);
                if(fps!=null)fps.setLayoutParams(fpsLayout());
            }
            return insets;
        });
        popup=new PopupWindow(root,-1,-1,false);popup.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(Color.TRANSPARENT));
        popup.setClippingEnabled(false);popup.setInputMethodMode(PopupWindow.INPUT_METHOD_NOT_NEEDED);
    }
    void show(){
        if(closed||activity.isFinishing())return;
        GameInput.attach(this);running=true;root.requestApplyInsets();
        if(!popup.isShowing())popup.showAtLocation(activity.getWindow().getDecorView(),Gravity.FILL,0,0);
        touch.setBlocked(!activity.hasWindowFocus()||dialog);gamepad.setEnabledInput(!dialog);
        handler.removeCallbacks(tick);handler.post(tick);updateFps();
    }
    void focus(boolean focused){if(!running)return;touch.setBlocked(!focused||dialog);gamepad.setEnabledInput(focused&&!dialog);if(!focused){desktop.release();cameraDrag.cancel();buildButtons.release();}updateFps();}
    private boolean toolScope(){
        return running&&nativeTouchContext()==toolContext&&nativeTouchGameSize()==toolSize&&nativeTouchLayoutEpoch()==toolEpoch;
    }
    private void closeToolWheel(){
        if(toolWheel==null)return;
        root.removeView(toolWheel);toolWheel=null;dialog=false;focus(activity.hasWindowFocus());
    }
    private void showToolWheel(){
        if(!running||dialog||!GamePreferences.showGameTools())return;
        buildButtons.release();
        toolContext=nativeTouchContext();toolSize=nativeTouchGameSize();toolEpoch=nativeTouchLayoutEpoch();
        if(toolContext!=TouchLayer.BUY&&toolContext!=TouchLayer.BUILD)return;
        dialog=true;touch.setBlocked(true);gamepad.setEnabledInput(false);
        // These games have no 45 degree button, and Life Stories has no sledgehammer.
        boolean life=GamePreferences.LIFESTORIES.equals(launch.distribution());
        toolWheel=ToolWheel.create(activity,root.getHeight(),action->action!=ToolWheel.ANGLE_45&&!(life&&action==ToolWheel.SLEDGEHAMMER),
            (label,icon)->{Button button=hud.button(R.string.tools_menu,icon);button.setContentDescription(label);return button;},
            action->{
                boolean valid=toolScope();closeToolWheel();
                if(!valid||!StoriesInput.nativeTouchToolMenu(action,toolContext,toolSize,toolEpoch))touchNotice(text(R.string.choose_tool));
            },this::closeToolWheel);
        root.addView(toolWheel,new FrameLayout.LayoutParams(-1,-1));
    }
    void pause(){if(closed)return;if(GameInput.attached(this))touch.cancelDrawing();closeToolWheel();if(cheats!=null)cheats.close();if(textEditor!=null)textEditor.dismiss();cameraDrag.cancel();running=false;handler.removeCallbacks(tick);if(GameInput.attached(this))touch.releaseAll();gamepad.release();desktop.release();buildButtons.release();if(fps!=null)fps.stop();popup.dismiss();}
    private FrameLayout.LayoutParams fpsLayout(){
        FrameLayout.LayoutParams at=new FrameLayout.LayoutParams(-1,-1);
        at.setMargins(safe.left,safe.top,safe.right,safe.bottom);return at;
    }
    private void updateFps(){
        String mode=launch.option("fps_counter");
        if(!java.util.Objects.equals(mode,fpsMode)){
            if(fps!=null){fps.stop();root.removeView(fps);}fpsMode=mode;
            fps=org.sims2.port.launcher.FpsOverlay.create(activity,mode,StoriesInput::nativeFrameTimes,
                StoriesInput::nativeRenderer,StoriesInput::nativeFpsLimit,StoriesInput::nativeGpuStrings);
            if(fps!=null)root.addView(fps,fpsLayout());
        }
        if(fps!=null){if(running&&activity.hasWindowFocus())fps.start();else fps.stop();}
    }
    void lowMemory(){
        if(closed)return;
        if(running){cameraDrag.cancel();touch.releaseAll();gamepad.release();desktop.release();}
        StoriesInput.nativeLowMemory();
    }
    void close(){
        if(closed)return;pause();closed=true;
        if(inputManager!=null)inputManager.unregisterInputDeviceListener(gamepad);
        GameInput.detach(this);
    }
    boolean key(KeyEvent event){return running&&(gamepad.key(event)||desktop.key(event));}
    boolean motion(MotionEvent event){return running&&gamepad.motion(event);}
    void back(){if(toolWheel!=null)closeToolWheel();else if(running)touch.back();}

    @Override public int[] nativeCursorFrame(int previous){return StoriesInput.nativeCursorFrame(previous);}
    @Override public void nativeKey(int vk,boolean down){StoriesInput.nativeKey(vk,down);}
    @Override public void nativeMouseButton(int button,boolean down){StoriesInput.nativeMouseButton(button,down);}
    @Override public void nativeMouseMove(float x,float y,boolean relative){StoriesInput.nativeMouseMove(x,y,relative);}
    @Override public void nativeMouseWarp(float x,float y){StoriesInput.nativeMouseWarp(x,y);}
    @Override public void nativeMouseWheel(int delta){StoriesInput.nativeMouseWheel(delta);}
    @Override public int nativeTouchContext(){return StoriesInput.nativeTouchContext();}
    @Override public boolean nativeTouchRewards(){return StoriesInput.nativeTouchRewards();}
    @Override public int nativeTouchHitKind(float x,float y){return StoriesInput.nativeTouchHitKind(x,y);}
    @Override public boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected){return StoriesInput.nativeCsPoint(x,y,detents,epoch,expected);}
    @Override public void nativeCsCancelPoint(){StoriesInput.nativeCsCancelPoint();}
    @Override public int nativeCsDragBegin(int key,float x,float y,long epoch){return cameraDrag.begin(key,x,y,epoch);}
    @Override public void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy){cameraDrag.sample(id,phase,x,y,dx,dy);}
    @Override public float[] nativeTouchUiPick(float x,float y,float diameter){return StoriesInput.nativeTouchUiPick(x,y,diameter);}
    @Override public long nativeTouchSwipeFeedback(){return StoriesInput.nativeTouchSwipeFeedback();}
    @Override public boolean nativeTouchFloorButtonUsed(){return StoriesInput.nativeTouchFloorButtonUsed();}
    @Override public GameActivity.WorldTarget[] nativeTouchTargets(float x,float y,int radius){return StoriesInput.nativeTouchTargets(x,y,radius);}
    @Override public boolean nativeTouchConfirmTarget(int x,int y,long key){return StoriesInput.nativeTouchConfirmTarget(x,y,key);}
    @Override public long nativeTouchToolToken(){return StoriesInput.nativeTouchToolToken();}
    @Override public long nativeTouchCursor(){return StoriesInput.nativeTouchCursor();}
    @Override public int nativeTouchObjectCost(){return StoriesInput.nativeTouchObjectCost();}
    @Override public boolean nativeTouchObjectPreview(long token){return StoriesInput.nativeTouchObjectPreview(token);}
    @Override public boolean nativeTestingCheats(){return StoriesInput.nativeTestingCheats();}
    @Override public long nativeTouchGameSize(){return StoriesInput.nativeTouchGameSize();}
    @Override public long nativeTouchLayoutEpoch(){return StoriesInput.nativeTouchLayoutEpoch();}
    @Override public long nativeTouchRotateObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction){return StoriesInput.nativeTouchRotateObject(x,y,tool,context,gameSize,layoutEpoch,direction);}
    @Override public long nativeTouchRotateObjectStatus(int serial){return StoriesInput.nativeTouchRotateObjectStatus(serial);}
    @Override public boolean nativeTouchObjectHeightCapable(long token){return StoriesInput.nativeTouchObjectHeightCapable(token);}
    @Override public long nativeTouchHeightObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction){return StoriesInput.nativeTouchHeightObject(x,y,tool,context,gameSize,layoutEpoch,direction);}
    @Override public int nativeTouchFillKind(){return StoriesInput.nativeTouchFillKind();}
    @Override public int nativeBuildToolMode(){return StoriesInput.nativeBuildToolMode();}
    @Override public boolean nativeTouchTooltip(float x,float y,boolean hold){return StoriesInput.nativeTouchTooltip(x,y,hold);}
    @Override public long nativeTouchFillRoom(float x,float y,long tool,int context,long gameSize,long layoutEpoch){return StoriesInput.nativeTouchFillRoom(x,y,tool,context,gameSize,layoutEpoch);}
    @Override public long nativeTouchFillRoomStatus(int serial){return StoriesInput.nativeTouchFillRoomStatus(serial);}
    @Override public int nativeTouchUiScale(){return StoriesInput.nativeTouchUiScale();}
    @Override public boolean nativeTouchSetUiScale(int percent){return StoriesInput.nativeTouchSetUiScale(percent);}
    @Override public boolean nativeTouchPanCas(float normalizedDy){return StoriesInput.nativeTouchPanCas(normalizedDy);}
    @Override public boolean nativeTouchCamera(float normalizedDx,float normalizedDy,float radians,float zoom,float pitch){return StoriesInput.nativeTouchCamera(normalizedDx,normalizedDy,radians,zoom,pitch);}
    @Override public boolean nativeTouchPan(float fromX,float fromY,float toX,float toY){return StoriesInput.nativeTouchPan(fromX,fromY,toX,toY);}
    @Override public void nativeTouchCameraContact(boolean active){StoriesInput.nativeTouchCameraContact(active);}
    @Override public boolean nativeTouchScroll(float x,float y,int amount,int context,long gameSize,long layoutEpoch){return StoriesInput.nativeTouchScroll(x,y,amount,context,gameSize,layoutEpoch);}
    @Override public long nativeTouchScrollOwner(){return StoriesInput.nativeTouchScrollOwner();}
    @Override public void nativeTouchStopFling(){StoriesInput.nativeTouchStopFling();}
    @Override public boolean nativeTouchFling(float x,float y,int amount,int context,long gameSize,long layoutEpoch,long owner){return StoriesInput.nativeTouchFling(x,y,amount,context,gameSize,layoutEpoch,owner);}
    @Override public boolean nativeTouchCatalogInfo(float x,float y,int context,long gameSize,long layoutEpoch){return StoriesInput.nativeTouchCatalogInfo(x,y,context,gameSize,layoutEpoch);}
    @Override public boolean nativeTouchClearCatalog(){return StoriesInput.nativeTouchClearCatalog();}
    @Override public boolean nativeTouchToolMenu(int action,int context,long gameSize,long layoutEpoch){return StoriesInput.nativeTouchToolMenu(action,context,gameSize,layoutEpoch);}
    @Override public byte[] nativeTouchReadText(float x,float y){return StoriesInput.nativeTouchReadText(x,y);}
    @Override public long nativeTouchReplaceText(byte[] utf8){return StoriesInput.nativeTouchReplaceText(utf8);}
    @Override public long nativeTouchReplaceTextStatus(int serial){return StoriesInput.nativeTouchReplaceTextStatus(serial);}
    @Override public void nativeTouchCancelText(){StoriesInput.nativeTouchCancelText();}
    @Override public String text(int resource,Object...args){return activity.getString(resource,args);}
    @Override public void touchNotice(String message){Toast.makeText(activity,message,Toast.LENGTH_LONG).show();}
    @Override public void logTouchDrop(String message){android.util.Log.i("Sims2",message);}
    @Override public void touchCheatMenuHint(){
        if(GamePreferences.takeCheatMenuHint(activity.getIntent().getStringExtra("userdata")!=null))touchNotice(text(R.string.cheat_menu_hint));
    }
    @Override public void touchObjectControlsChanged(){if(hud!=null)hud.refresh();}
    @Override public void touchCheatsRequested(){
        if(!running||dialog)return;
        final int context=StoriesInput.nativeTouchContext();
        final long size=StoriesInput.nativeTouchGameSize(),epoch=StoriesInput.nativeTouchLayoutEpoch();
        dialog=true;touch.setBlocked(true);gamepad.setEnabledInput(false);
        cheats=new CheatDialog(activity,new CheatDialog.Owner(){
            public boolean current(){return running&&StoriesInput.nativeTouchContext()==context&&
                StoriesInput.nativeTouchGameSize()==size&&StoriesInput.nativeTouchLayoutEpoch()==epoch;}
            public String[] rows(){return StoriesInput.nativeCheatRows();}
            public int execute(byte[] command){return StoriesInput.nativeCheatExecute(command);}
            public void cancel(){StoriesInput.nativeCheatCancel();}
            public void closed(){cheats=null;dialog=false;focus(activity.hasWindowFocus());}
        });
        cheats.show();
    }
    @Override public void chooseWorldTarget(GameActivity.WorldTarget[] targets,long size,java.util.function.BooleanSupplier current,
            java.util.function.Consumer<GameActivity.WorldTarget> choose){
        if(!running||dialog||!current.getAsBoolean())return;
        int width=root.getWidth(),height=root.getHeight();
        android.graphics.Rect safe=new android.graphics.Rect(this.safe.left,this.safe.top,width-this.safe.right,height-this.safe.bottom);
        final WorldTargetMenu[] menu=new WorldTargetMenu[1];
        menu[0]=new WorldTargetMenu(activity,width,height,safe,size,targets,current,(source,target)->{
            boolean valid=current.getAsBoolean();root.removeView(source);dialog=false;touch.setBlocked(false);
            if(valid)choose.accept(target);
        });
        menu[0].setOnClickListener(v->{root.removeView(menu[0]);dialog=false;touch.setBlocked(false);});
        dialog=true;touch.setBlocked(true);root.addView(menu[0],new FrameLayout.LayoutParams(-1,-1));
    }
    @Override public void touchSettingsRequested(){
        if(!running||dialog)return;dialog=true;touch.setBlocked(true);gamepad.setEnabledInput(false);
        LinearLayout content=new LinearLayout(activity);content.setOrientation(LinearLayout.VERTICAL);
        int pad=(int)(20*activity.getResources().getDisplayMetrics().density);content.setPadding(pad,pad,pad,pad);
        TextView scaleLabel=new TextView(activity);scaleLabel.setTextColor(Color.BLACK);content.addView(scaleLabel);
        SeekBar scale=new SeekBar(activity);scale.setMax(200);
        int chosen=GamePreferences.uiScaleChoice();if(chosen==0)chosen=StoriesInput.nativeUiScale();scale.setProgress(chosen-100);
        scaleLabel.setText(text(R.string.scale_value,chosen));content.addView(scale);
        final int[] scaleSerial={0};
        final Runnable applyScale=()->{
            final int serial=++scaleSerial[0];
            new Thread(()->{
                int wanted=GamePreferences.uiScaleChoice();boolean accepted=StoriesInput.nativeSetUiScale(wanted);
                int applied=StoriesInput.nativeUiScale();
                handler.post(()->{if(serial!=scaleSerial[0]||!running||!scaleLabel.isAttachedToWindow())return;
                    int saved=GamePreferences.uiScaleChoice();scaleLabel.setText(text(R.string.scale_value,saved));
                    if(!accepted||applied!=saved)touchNotice(text(R.string.port_settings_restart));
                });
            },"stories-ui-scale").start();
        };
        scale.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){
            public void onProgressChanged(SeekBar b,int v,boolean user){
                if(user){
                    if(!GamePreferences.uiScaleChoice(v+100)){int saved=GamePreferences.uiScaleChoice();if(saved==0)saved=StoriesInput.nativeUiScale();b.setProgress(saved-100);v=saved-100;}
                    else{handler.removeCallbacks(applyScale);handler.postDelayed(applyScale,200);}
                }
                scaleLabel.setText(text(R.string.scale_value,v+100));
            }
            public void onStartTrackingTouch(SeekBar b){handler.removeCallbacks(applyScale);}
            public void onStopTrackingTouch(SeekBar b){handler.removeCallbacks(applyScale);handler.post(applyScale);}
        });
        TouchControlSettings.append(activity,content,touch,()->{});
        CheckBox minimal=new CheckBox(activity);minimal.setText(GamePreferences.minimalGraphicsLabel(activity));minimal.setTextColor(Color.BLACK);
        minimal.setChecked(StoriesInput.nativeMinimalGraphics());content.addView(minimal);
        minimal.setOnClickListener(v->{
            boolean requested=minimal.isChecked();minimal.setEnabled(false);
            new Thread(()->{
                boolean applied=StoriesInput.nativeSetMinimalGraphics(requested);
                boolean actual=StoriesInput.nativeMinimalGraphics();
                handler.post(()->{if(!running||!minimal.isAttachedToWindow())return;minimal.setChecked(actual);minimal.setEnabled(true);if(!applied)touchNotice(text(R.string.port_settings_restart));});
            },"stories-graphics").start();
        });
        org.sims2.port.launcher.PortOptions.append(activity,content,launch,null);
        TextView restart=new TextView(activity);restart.setTextColor(Color.BLACK);restart.setText(text(R.string.port_settings_restart));content.addView(restart);
        TextView help=new TextView(activity);help.setTextColor(Color.BLACK);help.setText(text(R.string.gestures_help));content.addView(help);
        ScrollView scroll=new ScrollView(activity);scroll.addView(content);
        AlertDialog settings=new AlertDialog.Builder(activity,R.style.PortDialog).setTitle(text(R.string.interface_settings)).setView(scroll).setPositiveButton(text(R.string.close),null).create();
        settings.setOnDismissListener(d->{dialog=false;touch.showTargetArea(0);focus(activity.hasWindowFocus());});
        Button cheatsButton=new Button(activity);cheatsButton.setText(text(R.string.cheat_title));
        cheatsButton.setOnClickListener(v->{settings.dismiss();handler.post(()->touchCheatsRequested());});content.addView(cheatsButton);
        settings.show();
    }
    /** The same editor as GameActivity.showTextEditor; the replacement here is answered synchronously. */
    @Override public void touchTextRequested(float x,float y){
        if(!running||dialog)return;
        // Read fences the completed UI click and captures this field's full value and identity.
        byte[] existing=StoriesInput.nativeReadText(x,y);
        if(existing==null)return; // Unbound editors keep the original guest input path.
        String draft=new String(existing,java.nio.charset.StandardCharsets.UTF_8);
        dialog=true;touch.setBlocked(true);gamepad.setEnabledInput(false);
        AlertDialog.Builder builder=new AlertDialog.Builder(activity,R.style.PortDialog);
        final EditText field=new EditText(builder.getContext());FieldEditor.prepare(field,StoriesInput.nativeTextLimit(),draft);
        final AlertDialog editor=builder.setTitle(text(R.string.edit_text)).setView(field)
            .setPositiveButton(text(R.string.done),null).setNegativeButton(text(R.string.cancel),null).create();
        textEditor=editor;
        editor.setOnShowListener(d->{
            editor.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
                byte[] bytes=FieldEditor.bytes(field.getText().toString());
                if(bytes==null){field.setError(text(R.string.invalid_text));return;}
                int status=(int)StoriesInput.nativeReplaceText(bytes)&255;
                if(status==2||status==3){editor.dismiss();return;}
                field.setError(text(status==4||status==7?R.string.field_changed:status==5?R.string.text_cancelled:status==6?R.string.text_busy:R.string.text_unknown));
            });
            field.setOnEditorActionListener((v,action,event)->{
                if(action!=android.view.inputmethod.EditorInfo.IME_ACTION_DONE)return false;
                if(textEditor==editor)editor.getButton(AlertDialog.BUTTON_POSITIVE).performClick();
                return true;
            });
            field.requestFocus();field.post(()->{
                if(textEditor!=editor)return;
                ((android.view.inputmethod.InputMethodManager)activity.getSystemService(android.content.Context.INPUT_METHOD_SERVICE))
                    .showSoftInput(field,android.view.inputmethod.InputMethodManager.SHOW_IMPLICIT);
            });
        });
        editor.setOnDismissListener(d->{if(textEditor!=editor)return;textEditor=null;dialog=false;StoriesInput.nativeCancelText();focus(activity.hasWindowFocus());});
        editor.getWindow().setSoftInputMode(android.view.WindowManager.LayoutParams.SOFT_INPUT_ADJUST_NOTHING|android.view.WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE);
        editor.show();
        if(android.os.Build.VERSION.SDK_INT>=29)editor.getWindow().getDecorView().setForceDarkAllowed(false);
    }
}
