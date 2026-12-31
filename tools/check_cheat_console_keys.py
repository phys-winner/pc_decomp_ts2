"""Actual console bindings: physical Enter pairs/repeats, IME Done and dialog ownership."""
import argparse,subprocess,tempfile
from pathlib import Path
from check_touch import ROOT,JDK,method

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scratch',type=Path,default=ROOT/'build/check-cheat-console-keys')
    args=ap.parse_args();args.scratch.mkdir(parents=True,exist_ok=True)
    actual=method((ROOT/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8'),'    private void bindCheatSubmit(')
    sources={
        'android/view/KeyEvent.java':'''package android.view;public class KeyEvent{public static final int ACTION_DOWN=0,ACTION_UP=1,KEYCODE_ENTER=66,KEYCODE_NUMPAD_ENTER=160;int action,repeat;public KeyEvent(int a,int r){action=a;repeat=r;}public int getAction(){return action;}public int getRepeatCount(){return repeat;}}''',
        'android/view/inputmethod/EditorInfo.java':'package android.view.inputmethod;public class EditorInfo{public static final int IME_ACTION_DONE=6;}',
        'android/widget/EditText.java':'''package android.widget;public class EditText{public interface Editor{boolean action(Object v,int action,Object event);}public interface Key{boolean key(Object v,int code,android.view.KeyEvent e);}public Editor editor;public Key key;public void setOnEditorActionListener(Editor e){editor=e;}public void setOnKeyListener(Key k){key=k;}}''',
        'android/app/AlertDialog.java':'''package android.app;public class AlertDialog{public static final int BUTTON_POSITIVE=-1;public boolean showing=true;public boolean isShowing(){return showing;}public final Button button=new Button();public Button getButton(int id){if(id!=-1)throw new AssertionError();return button;}public static class Button{public boolean enabled=true;public int clicks;public void performClick(){if(enabled)++clicks;}}}''',
        'org/sims2/port/ConsoleKeys.java':'''package org.sims2.port;import android.app.AlertDialog;import android.widget.EditText;import android.view.KeyEvent;import android.view.inputmethod.EditorInfo;
public class ConsoleKeys{AlertDialog cheatDialog;'''+actual+'''
 public static void main(String[] args){
  ConsoleKeys owner=new ConsoleKeys();AlertDialog dialog=owner.cheatDialog=new AlertDialog();EditText field=new EditText();owner.bindCheatSubmit(field,dialog);
  for(int key:new int[]{66,160}){
   int before=dialog.button.clicks;assert field.key.key(field,key,new KeyEvent(0,0));assert dialog.button.clicks==before+1;
   assert field.key.key(field,key,new KeyEvent(0,1));assert field.key.key(field,key,new KeyEvent(1,0));assert dialog.button.clicks==before+1;
  }
  assert !field.key.key(field,111,new KeyEvent(0,0)):"Escape must reach the dialog";
  assert !field.editor.action(field,0,null):"unspecified IME action is not a second submit";
  assert field.editor.action(field,6,null)&&dialog.button.clicks==3;
  dialog.button.enabled=false;field.key.key(field,66,new KeyEvent(0,0));assert dialog.button.clicks==3;
  dialog.button.enabled=true;dialog.showing=false;field.key.key(field,66,new KeyEvent(0,0));field.editor.action(field,6,null);assert dialog.button.clicks==3;
  dialog.showing=true;owner.cheatDialog=new AlertDialog();field.key.key(field,66,new KeyEvent(0,0));field.editor.action(field,6,null);assert dialog.button.clicks==3;
  System.out.println("PASS actual console bindings: Enter/Numpad down once, repeated down and up consumed, IME Done, Execute admission, stale dialog and Escape forwarding");
 }
}'''}
    with tempfile.TemporaryDirectory(dir=args.scratch,prefix='console-keys-') as name:
        base=Path(name);files=[]
        for path,source in sources.items():
            out=base/path;out.parent.mkdir(parents=True,exist_ok=True);out.write_text(source,encoding='utf-8');files.append(str(out))
        subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-encoding','UTF-8','-d',str(base),*files],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(base),'org.sims2.port.ConsoleKeys'],check=True)

if __name__=='__main__':main()
