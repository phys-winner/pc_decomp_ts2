"""Run actual Activity cheat/dialog/lifecycle methods against instrumented Android boundaries."""
import json
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import check_touch as T

EXTRA = r'''
 BuildButtons buildButtons;
 Object neighborhoodSession;
 boolean isCastaway(){return false;}
 static boolean nativeNeighborhoodActive(boolean active){return true;}
 void bindHeightButton(android.widget.Button button,int direction){}
 void stopHeightRepeat(){}
 int cheatMenuContext;boolean cheatCatalogRequest;long cheatMenuSize,cheatMenuEpoch;
 java.util.List<CheatCommands.Command> cheats;
 static long cheatReply=(9L<<32)|1;static int nativeCheatRequests,nativeCheatCancels;static String lastCommand;
 static boolean mutateRows;static String[] rows={"motherLode\tAdd money","aging\ton|off","help\tAll commands"};
 static long nativeCheatsRequest(String command){nativeCheatRequests++;lastCommand=command;return cheatReply;}
 static long nativeCheatsStatus(int serial){return cheatReply;}
 static String[] nativeCheatsRows(int serial){if(mutateRows)layoutEpoch++;return rows;}
 static void nativeCheatsCancel(){nativeCheatCancels++;}
 boolean cheatRussian(){return true;}
 void showTouchSettings(){}
 void showToolMenu(){}
'''

CHECK = r'''package org.sims2.port;
import android.app.AlertDialog;import android.widget.*;
public class CheatsActivityCheck {
 static boolean blocked(GameActivity a)throws Exception{java.lang.reflect.Field f=TouchLayer.class.getDeclaredField("blocked");f.setAccessible(true);return f.getBoolean(a.touch);}
 static GameActivity start(){GameActivity a=new GameActivity();a.gamepad=new GamepadLayer();GameActivity.active=a;GameActivity.context=TouchLayer.LIVE;GameActivity.layoutEpoch++;a.createObjectControls(new FrameLayout(a));GameActivity.nativeCheatRequests=GameActivity.nativeCheatCancels=0;GameActivity.cheatReply=(9L<<32)|1;GameActivity.mutateRows=false;return a;}
 static void choose(AlertDialog d,int i){d.choice.call(d,i);d.dismiss();}
 static EditText editor(AlertDialog d){return(EditText)((LinearLayout)((ScrollView)d.view).child).children.get(0);}
 public static void main(String[] args)throws Exception{
  GameActivity a=start();a.showCheats();assert a.cheatSerial==9&&blocked(a)&&!a.gamepad.enabled&&GameActivity.nativeCheatRequests==1;
  a.showCheats();assert GameActivity.nativeCheatRequests==1;
  a.handleCheatReceipt((8L<<32)|2);assert a.cheatSerial==9&&a.cheatDialog==null;
  a.handleCheatReceipt((9L<<32)|2);assert a.cheatSerial==0&&a.cheatDialog.showing&&a.cheatDialog.choices.length==8&&blocked(a);
  AlertDialog groups=a.cheatDialog;choose(groups,0);assert a.cheatDialog!=groups&&!groups.showing&&a.cheatDialog.showing&&blocked(a)&&GameActivity.nativeCheatCancels==0;
  AlertDialog money=a.cheatDialog;choose(money,0);AlertDialog command=a.cheatDialog;assert editor(command).getText().toString().equals("motherLode")&&blocked(a);
  String help=((TextView)((LinearLayout)((ScrollView)command.view).child).children.get(1)).text;
  assert help.contains("50 000")&&help.contains("Синтаксис и справка оригинальной игры:\nAdd money");
  command.showing=false;command.getButton(-1).performClick();assert GameActivity.nativeCheatRequests==1;
  command.showing=true;a.cheatDialog=money;command.getButton(-1).performClick();assert GameActivity.nativeCheatRequests==1;a.cheatDialog=command;
  GameActivity.cheatReply=(10L<<32)|1;command.getButton(-1).performClick();assert a.cheatSerial==10&&!command.getButton(-1).enabled&&GameActivity.nativeCheatRequests==2;
  command.getButton(-1).performClick();assert GameActivity.nativeCheatRequests==2;
  command.dismiss();assert a.cheatDialog==null&&GameActivity.nativeCheatCancels==1&&blocked(a)&&!a.gamepad.enabled;
  a.handleCheatReceipt((10L<<32)|2);assert !blocked(a)&&a.gamepad.enabled;
  a=start();a.showCheats();GameActivity.events.clear();a.onBackPressed();assert GameActivity.nativeCheatCancels==1&&GameActivity.events.isEmpty();a.handleCheatReceipt((9L<<32)|5);assert !blocked(a)&&a.gamepad.enabled;
  a=start();a.showCheats();GameActivity.mutateRows=true;a.handleCheatReceipt((9L<<32)|2);assert a.cheatDialog==null&&!blocked(a)&&a.gamepad.enabled;
  a=start();a.showCheats();a.handleCheatReceipt((9L<<32)|2);a.onPause();assert GameActivity.nativeCheatCancels==1&&!a.gamepad.enabled;a.onResume();assert !a.gamepad.enabled;a.onWindowFocusChanged(true);assert blocked(a)&&!a.gamepad.enabled;
  a.cheatDialog.dismiss();assert !blocked(a)&&a.gamepad.enabled;
  a=start();a.showCheats();a.handleCheatReceipt((9L<<32)|2);AlertDialog old=a.cheatDialog;GameActivity b=start();a.onDestroy();assert !old.showing&&GameActivity.active==b&&GameActivity.nativeCheatCancels==0;
  a=start();a.showCheats();a.handleCheatReceipt((9L<<32)|2);a.showCheatConsole("help","");editor(a.cheatDialog).setText("help\nquit");int count=GameActivity.nativeCheatRequests;a.cheatDialog.getButton(-1).performClick();assert GameActivity.nativeCheatRequests==count;
  for(boolean castaway:new boolean[]{false,true}){
   a=start();a.touch=new TouchLayer(a,castaway);GameActivity.cheatReply=(9L<<32)|1;GameActivity.context=TouchLayer.OPTIONS|TouchLayer.LIVE;
   LinearLayout settings=new LinearLayout(a);a.settingsDialog=new AlertDialog();a.cheatsRow(settings,a);final GameActivity owner=a;
   a.settingsDialog.setOnDismissListener(d->owner.settingsDialog=null);a.settingsDialog.show();
   int asked=GameActivity.nativeCheatRequests;a.showCheats();assert GameActivity.nativeCheatRequests==asked:"the open port dialog refuses the list";
   ((android.widget.Button)settings.children.get(0)).performClick();android.os.Handler.advance(1);
   assert a.settingsDialog==null&&GameActivity.nativeCheatRequests==asked+1&&a.cheatSerial==9;
   a.handleCheatReceipt((9L<<32)|2);assert a.cheatDialog.showing&&a.cheatDialog.choices.length==8&&blocked(a);a.cheatDialog.dismiss();
  }
  System.out.println("PASS actual cheat Activity: catalog receipts/stale serial, dialog replacement, grouping, explicit Execute once, queued Back/dismiss cancellation, STARTED polling, layout race recovery, pause/resume/focus/gamepad and stale Activity destruction");
 }
}'''


def main():
    activity=(T.ROOT/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    native=T.NATIVE.replace('static int cheatRequests;static void touchCheatsRequested(){cheatRequests++;}static void nativeCheatsCancel(){}','')
    native=native.replace('boolean cheatUi(){return false;}','')+EXTRA
    signatures=['static final class WorldTarget','private void closeTargetMenu(','private boolean inputOverlayOpen(',
        'private android.graphics.drawable.GradientDrawable objectControlBackground(',
        'private TextView targetRadiusText(','private void positionTargetRadiusControls(',
        'private void closeToolMenu(',
        'private boolean canUsePhotoControls(','private void photoKey(',
        'private boolean cheatUi(','private String[] cheatGroupNames(','private String cheatTitle(','private String cheatHelp(','private boolean cheatMenuValid(',
        'private void showCheats(','private void showCheatDialog(','private AlertDialog.Builder cheatBuilder(',
        'private void showCheatGroups(','private void showCheatGroup(','private void showCheatConsole(',
        'private void bindCheatSubmit(',
        'private void handleCheatReceipt(','static void touchObjectControlsChanged(','static void touchCheatsRequested(',
        'private Button objectButton(','private void createObjectControls(','private void refreshObjectControls(',
        'private void releaseBuildButtons(', 'boolean touchBlockJustified(', 'static void logTouchDrop(',
        'private boolean ownsInput(','private void cancelTextSession(',
        'public void onBackPressed(','public void onWindowFocusChanged(','protected void onPause(',
        'protected void onResume(','protected void onDestroy(']
    # The port dialog's own row, over the actual cheat list below it.
    row=activity.find('        Button cheatsButton=new Button(dialogContext);')
    assert row>=0,'no Game cheats button in the Legacy and Castaway port dialog'
    row=activity[row:activity.index('        ScrollView scroll=',row)]
    native+='void cheatsRow(LinearLayout content,android.content.Context dialogContext){'+row+'}\n'
    native=native.replace(' LinearLayout heightControls;',' android.content.Context strings=this;static long nativeTouchCursor(){return 0;} LinearLayout heightControls;')
    native+='\n'.join(T.method(activity,s) for s in signatures)+'\n}'
    stubs=dict(T.STUBS)
    stubs['android/view/KeyEvent.java']='package android.view;public class KeyEvent{public static final int ACTION_DOWN=0,KEYCODE_ENTER=66,KEYCODE_NUMPAD_ENTER=160;public int getAction(){return ACTION_DOWN;}public int getRepeatCount(){return 0;}}'
    stubs['android/widget/EditText.java']=stubs['android/widget/EditText.java'].replace('public class EditText extends TextView {','public class EditText extends TextView {public interface Key{boolean key(Object v,int code,android.view.KeyEvent event);}public void setOnKeyListener(Key listener){}')
    view=stubs['android/view/View.java'];assert view.count('public void setEnabled(')==1
    stubs['android/view/View.java']=view.replace('public void setEnabled(','public int getVisibility(){return visibility;}public Object parent;public Object getParent(){return parent;}public int getLeft(){return 0;}public int getTop(){return 0;}private boolean selected;public void setSelected(boolean b){selected=b;}public boolean isSelected(){return selected;}public Object getBackground(){return background;}public android.content.res.Resources getResources(){return context.getResources();}public void setEnabled(')
    stubs['org/sims2/port/WorldTargetMenu.java']='package org.sims2.port;class WorldTargetMenu extends android.widget.FrameLayout{WorldTargetMenu(){super(new android.content.Context());}}'
    stubs['org/sims2/port/GamepadLayer.java']='package org.sims2.port;class GamepadLayer{boolean enabled=true;void release(){}void setEnabledInput(boolean v){enabled=v;}}'
    stubs['org/sims2/port/GalleryHygiene.java']='package org.sims2.port;final class GalleryHygiene{static void run(android.content.Context c,java.io.File profile){}}'
    stubs['org/sims2/port/DamagedPackageNotice.java']='package org.sims2.port;final class DamagedPackageNotice{void close(){}}'
    stubs['org/sims2/port/GamePreferences.java']=stubs['org/sims2/port/GamePreferences.java'].replace('class GamePreferences {','class GamePreferences {static int cameraSensitivity(){return 100;}static int cameraInertia(){return 0;}')
    stubs['android/hardware/input/InputManager.java']='package android.hardware.input;public class InputManager{public void unregisterInputDeviceListener(Object o){}}'
    dialog=stubs['android/app/AlertDialog.java']
    a=dialog.index('public static class Button {');b=dialog.index('\n public interface Click',a)
    dialog=dialog[:a]+'''public static class Button extends android.widget.Button {public Runnable action;public Button(){super(new android.content.Context());}public void performClick(){if(enabled){if(listener!=null)listener.click(this);else if(action!=null)action.run();}}public void click(){performClick();}}
'''+dialog[b:]
    dialog=dialog.replace('public Pair negative,choice;','public Pair negative,choice,neutral;')
    dialog=dialog.replace('public Builder setNegativeButton(String s,Pair p)',
        'public Builder setItems(String[] a,Pair p){d.choices=a;d.choice=p;return this;}public Builder setNeutralButton(String s,Pair p){d.neutral=p;return this;}public Builder setNegativeButton(String s,Pair p)')
    stubs['android/app/AlertDialog.java']=dialog.replace('public static class Button extends','public boolean isShowing(){return showing;}public static class Button extends')
    stubs['android/text/InputType.java']=stubs['android/text/InputType.java'].replace('TYPE_CLASS_TEXT=1','TYPE_TEXT_FLAG_NO_SUGGESTIONS=0x80000,TYPE_CLASS_TEXT=1')
    translations={s.attrib['name']:s.text for s in ET.parse(T.ROOT/'android/app/res/values-ru/strings.xml').getroot()}
    names=list(translations)
    constants=''.join('public static final int '+name+'='+str(i)+';' for i,name in enumerate(names))
    stubs['org/sims2/port/R.java']='package org.sims2.port;class R{static class style{static final int PortDialog=1234;}static class string{'+constants+'}static String[] values={'+','.join(json.dumps(translations[n],ensure_ascii=False) for n in names)+'};}'
    # The latched Ctrl/Shift buttons live in a class of their own (as check_touch.py uses it).
    stubs['org/sims2/port/BuildButtons.java']=(T.ROOT/'android/app/src/org/sims2/port/BuildButtons.java').read_text(encoding='utf-8')
    sources={**stubs,'org/sims2/port/GameActivity.java':native,'org/sims2/port/CheatsActivityCheck.java':CHECK}
    with tempfile.TemporaryDirectory(prefix='sims2-cheat-activity-') as folder:
        out=Path(folder);paths=[]
        for name,source in sources.items():
            path=out/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(source,encoding='utf-8');paths.append(str(path))
        paths.extend(str(T.ROOT/'android/app/src/org/sims2/port'/name) for name in ('GameInput.java','TouchLayer.java','CheatCommands.java'))
        subprocess.run([str(T.JDK/'bin/javac.exe'),'--release','8','-encoding','UTF-8','-d',str(out),*paths],check=True)
        subprocess.run([str(T.JDK/'bin/java.exe'),'-ea','-cp',str(out),'org.sims2.port.CheatsActivityCheck'],check=True)


if __name__=='__main__':main()
