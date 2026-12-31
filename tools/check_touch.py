"""Execute native-first touch input and actual Activity methods on the host JVM."""
import os,re,subprocess,tempfile,json,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
JDK=Path(os.environ.get("JAVA_HOME",r"C:\Portable\jdk-24.0.1"))
STUBS = {'android/content/Context.java': 'package android.content; public class Context {public static final String '
                                 'INPUT_SERVICE="input",INPUT_METHOD_SERVICE="ime",ALARM_SERVICE="alarm";public Object getSystemService(String s){return '
                                 'INPUT_SERVICE.equals(s)?new android.hardware.input.InputManager():ALARM_SERVICE.equals(s)?android.app.AlarmManager.instance:new android.view.inputmethod.InputMethodManager();} public '
                                 'android.content.res.Resources getResources(){return new '
                                 'android.content.res.Resources();}}',
 'android/content/res/Resources.java': 'package android.content.res; public class Resources { public '
                                       'Configuration getConfiguration(){return new Configuration();} public '
                                       'android.util.DisplayMetrics getDisplayMetrics() { return new '
                                       'android.util.DisplayMetrics(); } }',
 'android/content/res/Configuration.java': 'package android.content.res; public class Configuration {public java.util.List<java.util.Locale> getLocales(){return java.util.Collections.singletonList(java.util.Locale.US);}}',
 'android/util/Log.java': 'package android.util; public class Log {public static int i(String tag,String message){return 0;}}',
 'android/util/DisplayMetrics.java': 'package android.util; public class DisplayMetrics { public float '
                                     'density=1; }',
 'android/os/Looper.java': 'package android.os; public class Looper { public static Looper '
                           'getMainLooper(){return new Looper();} }',
 'android/os/Handler.java': 'package android.os;\n'
                            'import java.util.*;\n'
                            'public class Handler {\n'
                            '    static long now; static final List<Job> jobs=new ArrayList<>();\n'
                            '    static class Job { Runnable r; long at; Handler owner; Job(Runnable r,long '
                            'at,Handler owner){this.r=r;this.at=at;this.owner=owner;} }\n'
                            '    public Handler(Looper l){}\n'
                            '    public void post(Runnable r){postDelayed(r,0);}\n'
                            '    public void postDelayed(Runnable r,long delay){jobs.add(new '
                            'Job(r,now+delay,this));}\n'
                            '    public void removeCallbacks(Runnable '
                            'r){jobs.removeIf(j->j.owner==this&&j.r==r);}\n'
                            '    public void removeCallbacksAndMessages(Object '
                            'token){jobs.removeIf(j->j.owner==this);}\n'
                            '    public static long uptime(){return now;}\n'
                            '    public static void block(long delta){now+=delta;}\n'
                            '    public static void advance(long delta){\n'
                            '        long end=now+delta;\n'
                            '        for(;;){\n'
                            '            Job next=null;\n'
                            '            for(Job j:jobs) if(j.at<=Math.max(end,now) && (next==null || '
                            'j.at<next.at)) next=j;\n'
                            '            if(next==null) break;\n'
                            '            jobs.remove(next); now=Math.max(now,next.at); next.r.run();\n'
                            '        }\n'
                            '        now=Math.max(now,end);\n'
                            '    }\n'
                            '}',
 'android/view/View.java': 'package android.view;\n'
                           'public class View {\n'
                           '    private final android.content.Context context;public View(android.content.Context c){context=c;}public android.content.Context getContext(){return context;}\n'
                           '    public static int width=2400,height=1080;\n'
                           '    public int getWidth(){return width;} public int getHeight(){return height;}\n'
                           '    public static final int VISIBLE=0,GONE=8,LAYOUT_DIRECTION_LTR=0;public float rotation;public void setRotation(float a){rotation=a;}public void setLayoutDirection(int n){}public int visibility;public boolean enabled=true;public float alpha=1;public Object background;public String description;\n'
                           '    public void setVisibility(int v){visibility=v;}public void setEnabled(boolean b){enabled=b;}public void setAlpha(float v){alpha=v;}public void setBackground(Object b){background=b;}public void setContentDescription(String s){description=s;}\n'
                           '    public void setMinimumWidth(int n){}public void setMinimumHeight(int n){}\n'
                           '    public void setPadding(int a,int b,int c,int d){}\n'
                           '    public boolean onTouchEvent(MotionEvent e){return false;}\n'
                           '    public void setForceDarkAllowed(boolean b){}\n'
                           '    public java.util.List<android.graphics.Rect> exclusions;public void setSystemGestureExclusionRects(java.util.List<android.graphics.Rect> rects){exclusions=rects;}\n'
                           '    public void setTranslationX(float f){}public void setTranslationY(float f){}public void setBackgroundColor(int c){}public void invalidate(){} public boolean performHapticFeedback(int '
                           'c){return true;}\n'
                           '    public Object layout; public Object getLayoutParams(){return layout;} public void setLayoutParams(Object p){layout=p;}\n'
                           '    public int animationInvalidations;\n'
                           '    public void postInvalidateOnAnimation(){animationInvalidations++;}\n'
                           '    protected void onDetachedFromWindow(){}\n'
                           '    protected void onDraw(android.graphics.Canvas c){}\n'
                           '    protected void onSizeChanged(int w,int h,int ow,int oh){}\n'
                           '}',
 'android/view/MotionEvent.java': 'package android.view;\n'
                                  'public class MotionEvent {\n'
                                  '    public static final int '
                                  'ACTION_DOWN=0,ACTION_UP=1,ACTION_MOVE=2,ACTION_CANCEL=3,ACTION_POINTER_DOWN=5,ACTION_POINTER_UP=6;\n'
                                  '    long timestamp=android.os.Handler.uptime(); int action,index; int[] ids; float[] xs,ys; float[][] historicalXs,historicalYs;\n'
                                  '    public MotionEvent(int a,int i,int[] id,float[] x,float[] '
                                  'y){action=a;index=i;ids=id;xs=x;ys=y;}\n'
                                  '    public static MotionEvent obtain(MotionEvent e){MotionEvent copy=new MotionEvent(e.action,e.index,e.ids,e.xs,e.ys);copy.timestamp=e.timestamp;return copy.withHistory(e.historicalXs,e.historicalYs);}public static MotionEvent obtain(long down,long now,int action,float x,float y,int meta){return new MotionEvent(action,0,new int[]{0},new float[]{x},new float[]{y});}public void recycle(){}public int getActionMasked(){return action;} public int '
                                  'getActionIndex(){return index;}\n'
                                  '    public int getPointerId(int i){return ids[i];} public int '
                                  'getPointerCount(){return ids.length;}\n'
                                  '    public float getX(int i){return xs[i];} public float getY(int '
                                  'i){return ys[i];}\n'
                                  '    public float getX(){return xs[0];}public float getY(){return ys[0];}\n'
                                  '    public long getEventTime(){return timestamp;}\n'
                                  '    public MotionEvent withHistory(float[][] x,float[][] y){historicalXs=x;historicalYs=y;return this;}\n'
                                  '    public int getHistorySize(){return historicalXs==null?0:historicalXs.length;}\n'
                                  '    public float getHistoricalX(int pointer,int pos){return historicalXs[pos][pointer];}\n'
                                  '    public float getHistoricalY(int pointer,int pos){return historicalYs[pos][pointer];}\n'
                                  '    public int findPointerIndex(int id){for(int i=0;i<ids.length;i++) '
                                  'if(ids[i]==id)return i; return -1;}\n'
                                  '}',
 'android/os/Build.java': 'package android.os; public class Build {public static class VERSION {public '
                          'static int SDK_INT=36;}}',
 'android/view/HapticFeedbackConstants.java': 'package android.view; public class HapticFeedbackConstants '
                                              '{public static final int LONG_PRESS=0;}',
 'android/view/Surface.java': 'package android.view; public class Surface {public static final int '
                              'FRAME_RATE_COMPATIBILITY_DEFAULT=0;public void setFrameRate(float r,int c){}}',
 'android/view/SurfaceHolder.java': 'package android.view; public interface SurfaceHolder {Surface '
                                    'getSurface();}',
 'android/graphics/Paint.java': 'package android.graphics; public class Paint {public static final int '
                                'ANTI_ALIAS_FLAG=1;public enum Align {CENTER} public void setTextSize(float x){}public void setTextAlign(Align x){}public enum Style {STROKE} public Paint(int x){}public '
                                'void setStrokeWidth(float x){}public void setColor(int x){}public void '
                                'setStyle(Style x){}}',
 'android/graphics/Canvas.java': 'package android.graphics; public class Canvas {public float '
                                 'circleX,circleY,circleR;public String drawnText;public int circles;public void drawRoundRect(float a,float b,float c,float d,float e,float f,Paint p){}public void drawText(String s,float x,float y,Paint p){drawnText=s;}public void drawRect(float a,float '
                                 'b,float c,float d,Paint p){}public void drawLine(float a,float b,float '
                                 'c,float d,Paint p){}public void drawCircle(float a,float b,float c,Paint '
                                 'p){circleX=a;circleY=b;circleR=c;circles++;}}'}

STUBS.update({
'android/view/DisplayCutout.java':'''package android.view;public class DisplayCutout {int l,t,r,b;public DisplayCutout(int a,int c,int d,int e){l=a;t=c;r=d;b=e;}public int getSafeInsetLeft(){return l;}public int getSafeInsetTop(){return t;}public int getSafeInsetRight(){return r;}public int getSafeInsetBottom(){return b;}}''',
'android/content/res/ColorStateList.java':'''package android.content.res;public class ColorStateList {public static ColorStateList valueOf(int color){return new ColorStateList();}}''',
'android/widget/CheckBox.java':'''package android.widget;public class CheckBox extends TextView {public boolean checked;public interface Changed {void change(Object button,boolean value);}public Changed changed;public CheckBox(android.content.Context c){super(c);}public void setChecked(boolean v){checked=v;if(changed!=null)changed.change(this,v);}public boolean isChecked(){return checked;}public void setMinHeight(int h){}public void setPadding(int a,int b,int c,int d){}public void setButtonTintList(android.content.res.ColorStateList c){}public interface Click {void click(android.view.View v);}public void setOnClickListener(Click c){}public void setOnCheckedChangeListener(Changed c){changed=c;}}''',
'org/sims2/port/GamePreferences.java':'''package org.sims2.port;class GamePreferences {static final int MIN_TARGET_RADIUS=4,MAX_TARGET_RADIUS=48;static int radius=16;static boolean targetHint;static boolean targetRadiusHintShown(){return targetHint;}static void markTargetRadiusHintShown(){targetHint=true;}static int targetRadius(){return radius;}static void targetRadius(int r){radius=r;}static boolean swipes=true,hintShown=true;static boolean uiSwipeControls(){return swipes;}static boolean uiSwipeControls(boolean b){swipes=b;return true;}static boolean timeHintShown(){return hintShown;}static void markTimeHintShown(){hintShown=true;}static boolean testingHint;static boolean takeTestingCheatsHint(boolean qa){if(testingHint)return false;testingHint=true;return true;}}''',
'android/graphics/Rect.java':'''package android.graphics;public class Rect {public int left,top,right,bottom;public Rect(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}}''',
'android/graphics/Color.java':'''package android.graphics;public class Color {public static final int WHITE=-1,BLACK=0xff000000;public static int rgb(int r,int g,int b){return (255<<24)|(r<<16)|(g<<8)|b;}}''',
'android/graphics/drawable/GradientDrawable.java':'''package android.graphics.drawable;public class GradientDrawable {public int color,stroke,strokeColor;public float radius;public void setColor(int c){color=c;}public void setCornerRadius(float r){radius=r;}public void setStroke(int w,int c){stroke=w;strokeColor=c;}}''',
'android/view/Gravity.java':'''package android.view;public class Gravity {public static final int TOP=48,BOTTOM=80,LEFT=3,RIGHT=5,CENTER=17,CENTER_VERTICAL=16,CENTER_HORIZONTAL=1;}''',
'android/widget/FrameLayout.java':'''package android.widget;public class FrameLayout extends android.view.View {public interface Click {void click(Object v);}public Click click;public void setOnClickListener(Click c){click=c;}public java.util.List<Object> children=new java.util.ArrayList<>();public FrameLayout(android.content.Context c){super(c);}public void setClipChildren(boolean b){}public void addView(Object v,Object p){children.add(v);if(v instanceof android.view.View){((android.view.View)v).setLayoutParams(p);((android.view.View)v).parent=this;}}public void removeView(Object v){children.remove(v);}public static class LayoutParams {public int width,height,gravity,topMargin,leftMargin,rightMargin,bottomMargin;public LayoutParams(int w,int h){this(w,h,0);}public LayoutParams(int w,int h,int g){width=w;height=h;gravity=g;}}}''',
'android/graphics/Insets.java':'''package android.graphics;public class Insets {public int left,top,right,bottom;public Insets(int l,int t,int r,int b){left=l;top=t;right=r;bottom=b;}}''',
'android/view/RoundedCorner.java':'''package android.view;public class RoundedCorner {int radius;public RoundedCorner(int r){radius=r;}public int getRadius(){return radius;}}''',
'android/view/WindowInsets.java':'''package android.view;public class WindowInsets {public android.graphics.Insets safe;public DisplayCutout cutout;public int getSystemWindowInsetLeft(){return safe.left;}public int getSystemWindowInsetTop(){return safe.top;}public int getSystemWindowInsetRight(){return safe.right;}public int getSystemWindowInsetBottom(){return safe.bottom;}public DisplayCutout getDisplayCutout(){return cutout;}public RoundedCorner[] corners=new RoundedCorner[4];public WindowInsets(int l,int t,int r,int b){safe=new android.graphics.Insets(l,t,r,b);}public android.graphics.Insets getInsets(int type){assert type==3;return safe;}public RoundedCorner getRoundedCorner(int n){return corners[n];}public static class Type {public static int systemBars(){return 1;}public static int displayCutout(){return 2;}}}''',
'android/view/Display.java':'''package android.view;public class Display {Mode current;Mode[] modes;public Display(Mode c,Mode... m){current=c;modes=m;}public Mode getMode(){return current;}public Mode[] getSupportedModes(){return modes;}public static class Mode {int w,h;float hz;public Mode(int x,int y,float rate){w=x;h=y;hz=rate;}public int getPhysicalWidth(){return w;}public int getPhysicalHeight(){return h;}public float getRefreshRate(){return hz;}}}''',
'android/widget/Button.java':'''package android.widget;public class Button extends TextView {public void setSingleLine(boolean b){}public void setStateListAnimator(Object o){}public interface Click {void click(Object v);}public Click listener;public float textSize;public int textColor;public boolean caps;public Button(android.content.Context c){super(c);}public void setAllCaps(boolean b){caps=b;}public void setTextSize(float n){textSize=n;}public void setTextColor(int c){textColor=c;}public void setMinWidth(int n){}public void setMinHeight(int n){}public void setPadding(int a,int b,int c,int d){}public void setOnClickListener(Click c){listener=c;}public interface LongClick {boolean click(Object v);}public LongClick longListener;public void setOnLongClickListener(LongClick c){longListener=c;}public void performClick(){if(enabled&&listener!=null)listener.click(this);}}''',
'android/widget/ScrollView.java':'''package android.widget;public class ScrollView {public final android.content.Context context;public Object child;public ScrollView(android.content.Context c){context=c;}public void addView(Object view){child=view;}}''',
'android/R.java':'''package android;public class R {public static class style {public static final int Theme_Material_Light_Dialog_Alert=1234;}}''',
'android/content/Intent.java':'''package android.content;public class Intent {public static final int FLAG_ACTIVITY_NEW_TASK=1,FLAG_ACTIVITY_CLEAR_TASK=2;public boolean copied;public Intent(Context c,Class<?> k){}public Intent putExtras(Intent i){copied=true;return this;}public Intent addFlags(int f){return this;}public boolean hasExtra(String key){return false;}}''',
'android/app/PendingIntent.java':'''package android.app;public class PendingIntent {public static final int FLAG_CANCEL_CURRENT=1,FLAG_IMMUTABLE=2;public static PendingIntent getActivity(android.content.Context c,int n,android.content.Intent i,int flags){assert (flags&FLAG_IMMUTABLE)!=0&&i.copied;return new PendingIntent();}}''',
'android/app/AlarmManager.java':'''package android.app;public class AlarmManager {public static final int ELAPSED_REALTIME=3;public static final AlarmManager instance=new AlarmManager();public static int scheduled;public static boolean fail;public void set(int type,long at,PendingIntent p){assert type==ELAPSED_REALTIME&&at==1750;if(fail)throw new IllegalStateException();scheduled++;}}''',
'android/os/SystemClock.java':'''package android.os;public class SystemClock {public static long elapsedRealtime(){return 1000;}public static long uptimeMillis(){return android.os.Handler.uptime();}}''',
'android/os/Process.java':'''package android.os;public class Process {public static int kills;public static int myPid(){return 42;}public static void killProcess(int pid){assert pid==42;kills++;}}''',
'android/util/AtomicFile.java':'''package android.util;import java.io.*;public class AtomicFile {final File file;public static boolean fail;public static int writes;public AtomicFile(File f){file=f;}public FileOutputStream startWrite()throws IOException {if(fail)throw new IOException("disk full");file.getParentFile().mkdirs();return new FileOutputStream(new File(file+".new"));}public void finishWrite(FileOutputStream out)throws IOException {out.close();java.nio.file.Files.move(new File(file+".new").toPath(),file.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);writes++;}public void failWrite(FileOutputStream out){try{out.close();}catch(IOException e){}}}''',
'android/view/Window.java': 'package android.view; public class Window {public void setSoftInputMode(int v){}public View getDecorView(){return new View(new android.content.Context());}}',
'android/view/WindowManager.java': 'package android.view; public class WindowManager {public static class LayoutParams {public static final int SOFT_INPUT_ADJUST_NOTHING=1,SOFT_INPUT_STATE_ALWAYS_VISIBLE=2;}}',
'android/view/inputmethod/EditorInfo.java':'package android.view.inputmethod;public class EditorInfo {public static final int IME_ACTION_DONE=6,IME_FLAG_NO_EXTRACT_UI=33554432;}',
'android/view/inputmethod/InputMethodManager.java':'package android.view.inputmethod; public class InputMethodManager {public static final int SHOW_IMPLICIT=1;public static int shows;public void showSoftInput(Object v,int mode){assert v!=null;shows++;}}',
'android/text/InputFilter.java':'package android.text; public interface InputFilter {class LengthFilter implements InputFilter {public LengthFilter(int n){}}}',
'android/text/InputType.java':'package android.text; public class InputType {public static final int TYPE_CLASS_TEXT=1,TYPE_TEXT_FLAG_CAP_SENTENCES=2;}',
'android/widget/TextView.java':'''package android.widget;public class TextView extends android.view.View {public int icon;public void setCompoundDrawablesWithIntrinsicBounds(int a,int b,int c,int d){icon=b;}public String text="";public int textColor;public final android.content.Context context;public TextView(android.content.Context c){super(c);context=c;}public void setText(String s){text=s;}public void setTextColor(int c){textColor=c;}public void setTextSize(int s){}public void setGravity(int g){}}''',
'android/widget/EditText.java':'''package android.widget;public class EditText extends TextView {public void setHorizontallyScrolling(boolean b){}public void setMaxLines(int n){}public String error;public EditText(android.content.Context c){super(c);}public interface EditorAction {boolean action(Object v,int a,Object e);}public EditorAction editorAction;public int imeOptions;public void setImeOptions(int i){imeOptions=i;}public void setOnEditorActionListener(EditorAction l){editorAction=l;}public void setSingleLine(boolean b){}public void setInputType(int t){}public void setFilters(android.text.InputFilter[] f){}public void setSelection(int p){}public int length(){return text.length();}public String getText(){return text;}public void setError(String s){error=s;}public void requestFocus(){}public void post(Runnable r){new android.os.Handler(android.os.Looper.getMainLooper()).post(r);}}''',
'android/widget/LinearLayout.java':'''package android.widget;public class LinearLayout extends android.view.View {public static final int VERTICAL=1,HORIZONTAL=0;public java.util.List<Object> children=new java.util.ArrayList<>();public int orientation;public void setGravity(int g){}public LinearLayout(android.content.Context c){super(c);}public void setOrientation(int i){orientation=i;}public void setPadding(int a,int b,int c,int d){}public void addView(Object o){children.add(o);}public void addView(Object o,Object p){children.add(o);if(o instanceof android.view.View)((android.view.View)o).setLayoutParams(p);}public static class LayoutParams {public static final int WRAP_CONTENT=-2;public int width,height,leftMargin,rightMargin,topMargin;public LayoutParams(int w,int h){width=w;height=h;}}}''',
'android/widget/SeekBar.java':'''package android.widget;public class SeekBar extends android.view.View {public static SeekBar latest;public int progress,max;public OnSeekBarChangeListener listener;public SeekBar(android.content.Context c){super(c);latest=this;}public void setMax(int i){max=i;}public void setProgress(int i){progress=i;}public void setOnSeekBarChangeListener(OnSeekBarChangeListener l){listener=l;}public interface OnSeekBarChangeListener {void onProgressChanged(SeekBar b,int p,boolean user);void onStartTrackingTouch(SeekBar b);void onStopTrackingTouch(SeekBar b);}}''',
'android/app/AlertDialog.java':'''package android.app;
public class AlertDialog {
 public static final int BUTTON_POSITIVE=-1;public boolean showing;public Listener show,dismiss;public Pair negative,choice;public String[] choices;public int checked,theme;public Object view;
 public static class Button {public boolean enabled=true;public Runnable action;public void setEnabled(boolean b){enabled=b;}public void setOnClickListener(Click c){action=()->c.click(null);}public void performClick(){click();}public void click(){if(enabled&&action!=null)action.run();}}
 public interface Click {void click(Object v);}public interface Listener {void call(Object d);}public interface Pair {void call(Object d,int n);}
 public final Button positive=new Button();public void setOnDismissListener(Listener l){dismiss=l;}public void setOnShowListener(Listener l){show=l;}
 public Button getButton(int b){return positive;}public android.view.Window getWindow(){return new android.view.Window();}
 public void show(){showing=true;if(show!=null)show.call(this);}public void dismiss(){showing=false;if(dismiss!=null)dismiss.call(this);}public void cancel(){if(negative!=null)negative.call(this,0);dismiss();}
 public static class Builder {AlertDialog d=new AlertDialog();android.content.Context themed=new android.content.Context();public Builder(android.content.Context c){}public Builder(android.content.Context c,int theme){d.theme=theme;}public android.content.Context getContext(){return themed;}public Builder setTitle(String s){return this;}public Builder setView(Object v){d.view=v;return this;}public Builder setSingleChoiceItems(String[] a,int selected,Pair p){d.choices=a;d.checked=selected;d.choice=p;return this;}public Builder setPositiveButton(String s,Pair p){if(p!=null)d.positive.action=()->{p.call(d,-1);d.dismiss();};return this;}public Builder setNegativeButton(String s,Pair p){d.negative=p;return this;}public AlertDialog create(){return d;}}
}'''
})
STUBS.update({
 'android/view/ViewConfiguration.java': 'package android.view;public class ViewConfiguration {public static ViewConfiguration get(android.content.Context c){return new ViewConfiguration();}public int getScaledMinimumFlingVelocity(){return 50;}public int getScaledMaximumFlingVelocity(){return 8000;}}',
 'android/view/VelocityTracker.java': 'package android.view;public class VelocityTracker {public static float vx,vy;public static int records,recycles;public static VelocityTracker obtain(){return new VelocityTracker();}public void addMovement(MotionEvent e){records++;}public void computeCurrentVelocity(int u,int max){assert u==1000&&max>0;}public float getXVelocity(int id){return vx;}public float getYVelocity(int id){return vy;}public void recycle(){recycles++;}}',
 'android/widget/OverScroller.java': 'package android.widget;public class OverScroller {int vx,vy,x,y,ticks;boolean finished=true;public OverScroller(android.content.Context c){}public void forceFinished(boolean b){finished=b;}public void fling(int x,int y,int vx,int vy,int minX,int maxX,int minY,int maxY){assert minX<maxX&&minY<maxY;this.x=x;this.y=y;this.vx=vx;this.vy=vy;ticks=0;finished=false;}public boolean computeScrollOffset(){if(finished||ticks++>=5){finished=true;return false;}x+=vx/30;y+=vy/30;return true;}public int getCurrX(){return x;}public int getCurrY(){return y;}}'
})
STUBS['android/view/View.java']=STUBS['android/view/View.java'].replace('protected void onDraw(', 'public void announceForAccessibility(CharSequence text){} protected void onDraw(')
STUBS['android/view/View.java']=STUBS['android/view/View.java'].replace('protected void onDraw(', 'public static final int IMPORTANT_FOR_ACCESSIBILITY_NO=2;public void setImportantForAccessibility(int mode){} protected void onDraw(')
STUBS['org/sims2/port/GamePreferences.java']=STUBS['org/sims2/port/GamePreferences.java'].replace('static boolean swipes=', '''static boolean tools,floorHint;
static boolean heightButtons=true;static boolean objectHeightButtons(){return heightButtons;}static boolean objectHeightButtons(boolean value){heightButtons=value;return true;}
static boolean showGameTools(){return tools;}static boolean showGameTools(boolean value){tools=value;return true;}
static boolean floorHintShown(){return floorHint;}static void markFloorHintShown(){floorHint=true;}
static boolean swipes=''')

NATIVE = r'''package org.sims2.port;
import android.app.AlertDialog;import android.widget.*;import android.view.*;import android.text.*;
import android.content.res.ColorStateList;
import android.view.inputmethod.InputMethodManager;import android.view.inputmethod.EditorInfo;import java.nio.charset.StandardCharsets;import android.content.Context;
import android.app.AlarmManager;import android.app.PendingIntent;import android.content.Intent;import android.util.AtomicFile;import java.io.File;
import android.graphics.Color;
class ActivityBase extends Context {
 public Intent getIntent(){return new Intent(this,GameActivity.class);}
 public boolean hasWindowFocus(){return true;}public void onWindowFocusChanged(boolean f){}
 public void onBackPressed(){}public void surfaceCreated(SurfaceHolder h){}public void surfaceDestroyed(SurfaceHolder h){}
 public void finishAffinity(){}
 public void finish(){}
 protected void onPause(){}protected void onResume(){}protected void onDestroy(){}
}
public class GameActivity extends ActivityBase {
 static class Launch {static void openLauncher(GameActivity a,String id){}String distribution(){return "legacy";}}
 File galleryProfile; DamagedPackageNotice damagedPackageNotice;
 Launch launch=new Launch();
 static int context,kind=2,tool=1,picks,clicks,wheel,moves,warps,settingsRequests,textRequests,notices;
 static boolean cheatHint;static void touchCheatMenuHint(){if(!cheatHint){cheatHint=true;touchNotice(text(R.string.cheat_menu_hint));}}
 static long generation=1;static float x,y;static boolean mouse,rightMouse;static boolean[] keys=new boolean[0x21D];
 static java.util.List<String> events=new java.util.ArrayList<>();static Runnable onPick;
 static boolean cameraContact;static java.util.List<String> contactEvents=new java.util.ArrayList<>();
 static void nativeTouchCameraContact(boolean active){cameraContact=active;contactEvents.add("contact:"+active);}
 static java.util.function.BiFunction<Float,Float,Integer> hitAt;
 static int nativeTouchContext(){return context;}static long nativeTouchToolToken(){return(generation<<32)|(tool&0xffffffffL);}
 static boolean rewards;static boolean nativeTouchRewards(){return rewards;}
 static boolean photo;static boolean nativeTouchPhoto(){return photo;}
 static float pickX=-1,pickY=-1;static long swipeFeedback;static int flings;
 static boolean drawingBusy;
 static float[] nativeTouchUiPick(float x,float y,float diameter){assert diameter>0;if(drawingBusy)return new float[]{-1,x,y};int k=nativeTouchHitKind(x,y);return new float[]{k,pickX<0?x:pickX,pickY<0?y:pickY};}
 static long nativeTouchSwipeFeedback(){return swipeFeedback;}
 static boolean floorButtonUsed;static boolean nativeTouchFloorButtonUsed(){return floorButtonUsed;}
 static long nativeTouchScrollOwner(){return 123;}
 static int flingStops;static void nativeTouchStopFling(){flingStops++;}
 static boolean nativeTouchFling(float x,float y,int amount,int mode,long size,long epoch,long owner){assert owner==123;flings++;return nativeTouchScroll(x,y,amount,mode,size,epoch);}
 static WorldTarget[] worldTargets,shownTargets;
 static java.util.function.Consumer<WorldTarget> chooseTarget;
 static boolean confirmTarget=true;
 static int pickedRadius,targetQueries,csClicks,csWheel,csCancels;
 static float csX,csY;
 static boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected){
  if((int)expected==3||(int)expected==4)assert expected==nativeTouchToolToken();
  assert epoch==layoutEpoch;
  csX=x;csY=y;if(detents==0)csClicks++;else csWheel+=detents;return true;
 }
 static void nativeCsCancelPoint(){csCancels++;}
 static int csDragId,csDragKey,csPan,csOrbit,csEnd,csAbort,csMoves,csYaw,csPitch;
 static float csAnchorX,csMoveX;
 static int nativeCsDragBegin(int key,float x,float y,long epoch){
  assert epoch==layoutEpoch&&csDragKey==0;
  csAnchorX=x;
  csDragKey=key;if(key==2)csPan++;else if(key==4)csOrbit++;else throw new AssertionError();return ++csDragId;
 }
 static void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy){
  assert id==csDragId&&csDragKey!=0;
  if(phase==3){csMoves++;csMoveX=x;if(dx!=0)csYaw++;if(dy!=0)csPitch++;}
  else {if(phase==5)csEnd++;else{assert phase==6;csAbort++;}csDragKey=0;}
 }
 static WorldTarget[] nativeTouchTargets(float x,float y,int radius){
  targetQueries++;pickedRadius=radius;
  if((nativeTouchHitKind(x,y)&3)!=2)return null;
  int px=Math.round(x*2400),py=Math.round(y*1080);
  return worldTargets!=null?worldTargets:new WorldTarget[]{new WorldTarget(px,py,px,py,0,new byte[0])};
 }
 static boolean nativeTouchConfirmTarget(int x,int y,long key){return confirmTarget;}
 static void chooseWorldTarget(WorldTarget[] targets,long size,java.util.function.BooleanSupplier current,java.util.function.Consumer<WorldTarget> choose){shownTargets=targets;chooseTarget=choose;}
 WorldTargetMenu targetMenu;
 static long gameSize=(1080L<<32)|2400,layoutEpoch;
 static int nativeTouchObjectCost(){return 80;}static boolean nativeTouchObjectPreview(long token){return token==nativeTouchToolToken();}
 static long nativeTouchGameSize(){return gameSize;}static long nativeTouchLayoutEpoch(){return layoutEpoch;}
 static int lastDirection,rotateCalls,rotatePolls,rotatePollSerial,rotationEffects;static boolean selectedObject=true;
 static long rotateReply=2,rotateStatus=(42L<<32)|2,rotateToken,rotateSize,rotateEpoch;static int rotateContext;static float rotateX,rotateY;
 static long nativeTouchRotateObject(float xx,float yy,long tok,int mode,long size,long epoch,int direction){
  assert direction==-1||direction==1;lastDirection=direction;
  rotateCalls++;rotateToken=tok;rotateContext=mode;rotateSize=size;rotateEpoch=epoch;rotateX=xx;rotateY=yy;
  if(!selectedObject||tok!=nativeTouchToolToken()||mode!=context||size!=gameSize||epoch!=layoutEpoch||kind!=2)return 4;
  if((rotateReply&255)==2)rotationEffects++;return rotateReply;
 }
 static boolean heightCapable=true;static int heightCalls,heightDirection;static long heightReply=2;
 static boolean nativeTouchObjectHeightCapable(long token){return heightCapable&&selectedObject&&token==nativeTouchToolToken();}
 static long nativeTouchHeightObject(float x,float y,long token,int mode,long size,long epoch,int direction){
  assert nativeTouchObjectHeightCapable(token);assert size==gameSize&&epoch==layoutEpoch&&mode==context;
  heightCalls++;heightDirection=direction;return heightReply;
 }
 static long nativeTouchRotateObjectStatus(int serial){rotatePolls++;rotatePollSerial=serial;return rotateStatus;}
 static int fillKind,fillCalls,fillPolls,fillPollSerial,fillEffects;static float fillX,fillY;
 static long fillReply=2,fillStatus=(43L<<32)|2,fillToken,fillSize,fillEpoch;static int fillContext;
 static int nativeTouchFillKind(){return fillKind;}
 static long nativeTouchFillRoom(float xx,float yy,long tok,int mode,long size,long epoch){
  fillCalls++;fillX=xx;fillY=yy;fillToken=tok;fillContext=mode;fillSize=size;fillEpoch=epoch;
  if((fillKind!=1&&fillKind!=2)||tool!=3||mode!=512||tok!=nativeTouchToolToken()||mode!=context||size!=gameSize||epoch!=layoutEpoch||kind!=2)return 4;
  if((fillReply&255)==2)fillEffects++;return fillReply;
 }
 static long nativeTouchFillRoomStatus(int serial){fillPolls++;fillPollSerial=serial;return fillStatus;}
 static int nativeTouchHitKind(float xx,float yy){picks++;events.add("pick");contactEvents.add("pick:"+cameraContact);if(onPick!=null){Runnable r=onPick;onPick=null;r.run();}return hitAt==null?kind:hitAt.apply(xx,yy);}
 static void nativeKey(int k,boolean d){if(k!=540)keys[k]=d;events.add("key:"+k+":"+d);}
 static void nativeMouseButton(int b,boolean d){contactEvents.add("button:"+cameraContact);if(b==1){rightMouse=d;events.add("right:"+d);return;}mouse=d;if(d)clicks++;events.add("button:"+d+":"+Math.round(x*2400)+":"+Math.round(y*1080));}
 static void nativeMouseMove(float xx,float yy,boolean r){contactEvents.add("move:"+cameraContact);x=xx;y=yy;moves++;events.add("move:"+Math.round(x*2400)+":"+Math.round(y*1080));}
 static void nativeMouseWarp(float xx,float yy){contactEvents.add("warp:"+cameraContact);x=xx;y=yy;warps++;events.add("warp");}
 static void nativeMouseWheel(int delta){wheel+=delta;events.add("wheel");}
 static int uiScale=200,scaleCalls;static boolean scaleAccept=true,scaleApply=true;
 static int nativeTouchUiScale(){return uiScale;}static boolean nativeTouchSetUiScale(int value){scaleCalls++;if(scaleAccept&&scaleApply)uiScale=value;return scaleAccept;}
 static int casPans;static float panTotal;static boolean nativeTouchPanCas(float dy){casPans++;panTotal+=dy;return true;}
 static int cameraCommands;static float cameraDx,cameraDy,cameraTurn,cameraZoom,cameraPitch;
 static boolean nativeTouchCamera(float dx,float dy,float radians,float zoom,float pitch){cameraPitch+=pitch;cameraZoom+=zoom;cameraCommands++;cameraDx+=dx;cameraDy+=dy;cameraTurn+=radians;events.add("camera");return true;}
 static boolean nativeTouchPan(float x,float y,float xx,float yy){return nativeTouchCamera(xx-x,yy-y,0,0,0);}
 static int scrolls,scrollAmount,infos;static boolean scrollAccept=true;
 static float scrollX,scrollY;
 static boolean nativeTouchScroll(float x,float y,int amount,int mode,long size,long epoch){assert mode==context&&size==gameSize&&epoch==layoutEpoch;scrollX=x;scrollY=y;scrolls++;scrollAmount+=amount;return scrollAccept;}
 static boolean nativeTouchCatalogInfo(float x,float y,int mode,long size,long epoch){assert mode==context&&size==gameSize&&epoch==layoutEpoch;infos++;return true;}
 static int toolMenuRequests,lastToolMenuAction;static boolean nativeTouchToolMenu(int action,int mode,long size,long epoch){assert action>=0&&action<9&&mode==context&&size==gameSize&&epoch==layoutEpoch;toolMenuRequests++;lastToolMenuAction=action;events.add("tool-menu:"+action);return true;}
 static int catalogClears;static boolean nativeTouchClearCatalog(){assert keys[72]||keys[27]||keys[539]||context==512&&tool==3&&fillKind!=0;catalogClears++;events.add("catalog-clear");return true;}
 static byte[] original="Сенсор".getBytes(StandardCharsets.UTF_8),replaced;static int reads,replaces,polls,cancels,lastSerial;
 static long replaceReceipt=2,statusReceipt=2;
 static byte[] nativeTouchReadText(float x,float y){reads++;return original;}static int nativeTextLimit(){return 128;}static int buildTool,buildIdentity=1;static int nativeBuildToolMode(){return buildTool|100<<8|buildIdentity<<17;}static int decoration,removals;static boolean removeHit=true;static int nativeDecorationToken(){return decoration;}static boolean removalBusy,removalSlow;static int reply;
 static int nativeRemoveDecoration(int token,float x,float y,long size,long epoch,int probe){
  assert token==decoration;
  if(removalBusy)return 0;
  if((token&3)==1){if(probe==0)return 21;assert probe==21;if(kind==1){reply=2;return 22;}}
  removals++;events.add("remove:"+(token&3)+":"+Math.round(x*100));if(removeHit)decoration=4|1;reply=removeHit?1:-1;return 22;}
 static int nativeDecorationResult(int serial){assert serial==22;return removalSlow?0:reply;}
 static int tooltips;static boolean nativeTouchTooltip(float x,float y,boolean hold){tooltips++;return true;}
 static long nativeTouchReplaceText(byte[] b){replaces++;replaced=b;return replaceReceipt;}
 static long nativeTouchReplaceTextStatus(int s){polls++;lastSerial=s;return statusReceipt;}
 static void nativeTouchCancelText(){cancels++;}
 static int cheatRequests;static void touchCheatsRequested(){cheatRequests++;}static void nativeCheatsCancel(){}
 static boolean testingCheatsEnabled;static boolean nativeTestingCheats(){return testingCheatsEnabled;}
 static void nativeTestingCheatsShift(boolean on){}
 boolean cheatUi(){return false;}
 static String lastNotice;static void touchNotice(String s){notices++;lastNotice=s;}
 static String text(int id,Object...args){return String.format(java.util.Locale.ROOT,R.values[id],args);}
 static void touchSettingsRequested(){settingsRequests++;}
 static Runnable onTextRequest;static void touchTextRequested(float x,float y){textRequests++;if(onTextRequest!=null){Runnable r=onTextRequest;onTextRequest=null;r.run();}}
 static Object currentSurface;static int surfaceCalls,pauseCalls;static boolean paused;
 static void nativeSurface(Object s){currentSurface=s;surfaceCalls++;layoutEpoch++;}static void nativePause(boolean b){contactEvents.add("pause:"+b+":"+cameraContact);paused=b;pauseCalls++;if(b)layoutEpoch++;}
 static void nativePreviewContact(boolean active){}
 static GameActivity active,engineOwner;Thread backupWorker;boolean started=true,firstFrame,resumed,startupCancelled;float preferredRefreshRate=120;
 GamepadLayer gamepad;TouchLayer touch=new TouchLayer(this,false);android.os.Handler controlHandler=new android.os.Handler(android.os.Looper.getMainLooper());Runnable updateControls=()->{};
 AlertDialog settingsDialog,textDialog,languageDialog,cheatDialog;EditText textEditor;TextView scaleStatus;SeekBar scaleControl;int textSerial,desiredScale,lastSubmittedScale,cheatSerial;boolean scaleRequested;String textDraft="";
 LinearLayout heightControls;Button raiseButton,lowerButton;Runnable heightRepeat;
 LinearLayout objectControls,targetRadiusTextPanel;TextView objectCost,targetRadiusHint;Button rotateButton,rotateLeftButton,placeButton,cancelButton,helpButton,toolsButton;FrameLayout root=new FrameLayout(this),toolMenu,targetRadiusPanel;int toolMenuContext;long toolMenuSize,toolMenuEpoch;
 CheckBox testingCheats;
 LinearLayout photoControls;View fpsOverlay;
 FrameLayout.LayoutParams fpsLayout(){return new FrameLayout.LayoutParams(-1,-1);}
 void updateFpsOverlay(){}void stopFpsOverlay(){}
 int safeLeft,safeTop,safeRight,safeBottom;
 File base;
 void hideSystemUi(){}
'''
CHECK=r'''package org.sims2.port;
import android.os.Handler;import android.view.MotionEvent;import android.widget.*;
public class TouchCheck {
 static MotionEvent event(int a,int i,int[] ids,float[] x,float[] y){return new MotionEvent(a,i,ids,x,y);}
 static MotionEvent one(int a,float x,float y){return event(a,0,new int[]{7},new float[]{x},new float[]{y});}
 static MotionEvent two(int a,int i,float x,float y,float xx,float yy){return event(a,i,new int[]{7,19},new float[]{x,xx},new float[]{y,yy});}
 static MotionEvent three(int a,int i){return event(a,i,new int[]{7,19,31},new float[]{400,700,1000},new float[]{400,400,400});}
 static TouchLayer layer(int mode,int kind,int tool){GameActivity.context=mode;GameActivity.kind=kind;GameActivity.tool=tool;GameActivity.generation++;GameActivity.hitAt=null;GameActivity.onPick=null;GameActivity.fillKind=0;TouchLayer t=new TouchLayer(new android.content.Context(),false);t.syncContext(mode);return t;}
 static void tap(TouchLayer t,float x,float y){t.onTouchEvent(one(0,x,y));t.onTouchEvent(one(1,x,y));}
 static void clean(){Handler.advance(1000);assert !GameActivity.mouse&&!GameActivity.rightMouse;for(boolean b:GameActivity.keys)assert !b;}
 static void noExtra(TouchLayer t){t.releaseAll();clean();}
 /** The port's "Cancel" for a drag (539) or the Escape of the player (27). */
 static boolean escaped(String s){return s.startsWith("key:27:")||s.startsWith("key:539:");}
 static TouchLayer cafLayer(boolean cs,int kind){
  layer(TouchLayer.CAS,kind,0);
  TouchLayer t=new TouchLayer(new android.content.Context(),cs);t.syncContext(TouchLayer.CAS);return t;
 }
 static void cafGestures(){
  for(boolean cs:new boolean[]{false,true}){
   TouchLayer t=cafLayer(cs,2);int cmds=GameActivity.cameraCommands;
   GameActivity.events.clear();t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,700,600));
   assert GameActivity.mouse&&GameActivity.events.contains("move:700:500"):"CAF shares native horizontal model drag cs="+cs+" events="+GameActivity.events;
   t.onTouchEvent(two(5,1,700,600,900,600));assert !GameActivity.mouse;
   assert GameActivity.events.stream().noneMatch(s->escaped(s)):"adding a finger releases CAF capture without Escape";
   noExtra(t);
   t=cafLayer(cs,2);GameActivity.events.clear();
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,500,700));
   assert GameActivity.mouse&&GameActivity.events.contains("move:500:500"):"vertical CAF drag keeps native X and Y fixed";
   noExtra(t);
   t=cafLayer(cs,2);int targets=GameActivity.targetQueries,clicks=GameActivity.clicks;
   tap(t,500,500);clean();assert GameActivity.targetQueries==targets&&GameActivity.clicks==clicks+1:"CAF scene tap reaches native mouse, not world target packets";
   t=cafLayer(cs,2);int wheel=GameActivity.wheel,warps=GameActivity.warps;
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));
   assert GameActivity.warps==warps+2:"pinch wheel stays at first CAF contact";
   t.onTouchEvent(two(2,0,496,500,704,500));assert GameActivity.wheel==wheel;
   t.onTouchEvent(two(2,0,495,500,705,500));assert GameActivity.wheel==wheel+120:"4.77 percent separation emits one positive wheel notch";
   t.onTouchEvent(two(2,0,500,500,700,500));assert GameActivity.wheel==wheel;
   // Translation and twist at constant separation cannot reach the world camera.
   t.onTouchEvent(two(2,0,600,600,800,600));
   t.onTouchEvent(two(2,0,700,500,700,700));
   assert GameActivity.wheel==wheel&&GameActivity.cameraCommands==cmds;
   noExtra(t);
   for(int lift:new int[]{0,1}){
    t=cafLayer(cs,2);t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));
    t.onTouchEvent(two(2,0,400,500,800,500));t.onTouchEvent(two(6,lift,400,500,800,500));
    wheel=GameActivity.wheel;int remaining=lift==0?19:7;
    t.onTouchEvent(event(2,0,new int[]{remaining},new float[]{1200},new float[]{800}));
    t.onTouchEvent(event(1,0,new int[]{remaining},new float[]{1200},new float[]{800}));
    assert GameActivity.wheel==wheel&&!GameActivity.mouse&&GameActivity.cameraCommands==cmds;noExtra(t);
   }
   for(boolean uiFirst:new boolean[]{false,true}){
    t=cafLayer(cs,uiFirst?1:2);wheel=GameActivity.wheel;
    t.onTouchEvent(one(0,500,500));GameActivity.kind=uiFirst?2:1;
    t.onTouchEvent(two(5,1,500,500,700,500));t.onTouchEvent(two(2,0,300,400,900,600));
    assert GameActivity.wheel==wheel&&GameActivity.cameraCommands==cmds:"CAF rejects mixed panel/scene pairs";
    noExtra(t);
   }
   t=cafLayer(cs,2);GameActivity.events.clear();t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,700,500));
   t.syncContext(0);assert !GameActivity.mouse;
   assert GameActivity.events.stream().noneMatch(s->escaped(s));noExtra(t);
  }
 }
 static void castawayPoints(){
  GameActivity.context=TouchLayer.BUY;GameActivity.kind=2;GameActivity.tool=0;
  TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(TouchLayer.BUY);
  int legacyTargets=GameActivity.targetQueries,legacyCamera=GameActivity.cameraCommands,mouse=GameActivity.clicks;
  tap(t,1000,500);Handler.advance(50);
  assert GameActivity.csClicks==1&&GameActivity.csX==1000f/2400&&GameActivity.csY==500f/1080:GameActivity.csClicks+" at "+GameActivity.csX+","+GameActivity.csY+" q="+GameActivity.targetQueries;
  // Castaway drag offers never call Legacy camera or send ordinary host RMB.
  int contacts=GameActivity.contactEvents.size(),moves=GameActivity.moves;
  float panDx=GameActivity.cameraDx;
  for(int end:new int[]{1,3}){
   t.onTouchEvent(one(0,1000,500));t.onTouchEvent(one(2,1020,500));t.onTouchEvent(one(end,1020,500));Handler.advance(50);
   assert GameActivity.csClicks==1&&!GameActivity.rightMouse;
  }
  // One-finger CS camera is nativeTouchPan (two pans). No nativeCsDragBegin.
  t.onTouchEvent(one(0,1000,500));t.onTouchEvent(two(5,1,1000,500,1200,500));
  assert GameActivity.cameraCommands==legacyCamera+2&&Math.abs(GameActivity.cameraDx-(panDx+40f/2400))<1e-4;
  assert GameActivity.csPan==0&&GameActivity.csOrbit==0&&GameActivity.csDragKey==0&&GameActivity.csMoves==0;
  // Two fingers call nativeTouchCamera (yaw, then pitch). Not a CS key-2/key-4 drag.
  int pairCam=GameActivity.cameraCommands;float pairTurn=GameActivity.cameraTurn,pairPitch=GameActivity.cameraPitch;
  t.onTouchEvent(two(2,0,1100,400,1100,600));assert GameActivity.cameraTurn>pairTurn;
  t.onTouchEvent(two(2,0,1100,450,1100,650));
  t.onTouchEvent(two(2,0,1000,500,1200,500));assert GameActivity.csWheel==0;
  t.onTouchEvent(two(6,1,1000,500,1200,500));
  t.onTouchEvent(one(2,1030,510));t.onTouchEvent(one(1,1030,510));Handler.advance(50);
  assert GameActivity.cameraCommands==pairCam+4&&Math.abs(GameActivity.cameraTurn-pairTurn)<1e-3;
  assert GameActivity.csOrbit==0&&GameActivity.csPan==0&&GameActivity.csYaw==0&&GameActivity.csPitch==0&&GameActivity.csDragKey==0;
  for(int dx:new int[]{0,50}){
   int cams=GameActivity.cameraCommands;float pitched=GameActivity.cameraPitch;
   t.onTouchEvent(one(0,1000,500));t.onTouchEvent(two(5,1,1000,500,1200,500));
   t.onTouchEvent(two(2,0,1000+dx,540,1200+dx,540));
   assert GameActivity.cameraCommands==cams+1&&GameActivity.csPan==0&&GameActivity.csOrbit==0&&GameActivity.csDragKey==0;
   if(dx==0)assert GameActivity.cameraPitch>pitched;else assert GameActivity.cameraPitch==pitched;
   assert GameActivity.csWheel==0;
   t.onTouchEvent(one(3,1050,540));
  }
  float zoomed=GameActivity.cameraZoom;
  t.onTouchEvent(one(0,1000,500));t.onTouchEvent(two(5,1,1000,500,1200,500));
  t.onTouchEvent(two(2,0,990,500,1210,500));assert GameActivity.csWheel==0&&GameActivity.cameraZoom>zoomed;
  t.onTouchEvent(two(2,0,980,500,1220,500));assert GameActivity.csWheel==0&&GameActivity.cameraZoom>zoomed;
  assert GameActivity.csX==1000f/2400&&GameActivity.csY==500f/1080;
  float pinched=GameActivity.cameraZoom;
  t.onTouchEvent(two(2,0,1010,500,1190,500));assert GameActivity.cameraZoom<pinched&&GameActivity.csWheel==0;
  int cancels=GameActivity.csCancels;t.onTouchEvent(one(3,980,500));assert GameActivity.csCancels==cancels+1;
  for(String e:GameActivity.contactEvents.subList(contacts,GameActivity.contactEvents.size()))assert !e.startsWith("button:"):e;
  assert GameActivity.moves==moves&&GameActivity.targetQueries==legacyTargets+1&&GameActivity.cameraCommands>legacyCamera&&GameActivity.clicks==mouse;
  GameActivity.kind=1;tap(t,900,500);Handler.advance(150);
  assert GameActivity.clicks==mouse+1&&GameActivity.csClicks==1;
  noExtra(t);
  // CS text is an ordinary UI click followed by the shared editor request.
  // Opening its Android overlay balances input without invoking world/camera work.
  GameActivity.context=1;GameActivity.kind=17;
  TouchLayer editor=new TouchLayer(new android.content.Context(),true);editor.syncContext(1);
  int edits=GameActivity.textRequests,points=GameActivity.csClicks;
  GameActivity.onTextRequest=()->{assert !GameActivity.mouse;editor.setBlocked(true);};
  tap(editor,600,400);Handler.advance(139);assert GameActivity.textRequests==edits;
  Handler.advance(1);assert GameActivity.textRequests==edits+1&&GameActivity.clicks==mouse+2;
  assert GameActivity.csClicks==points&&GameActivity.targetQueries==legacyTargets+1&&GameActivity.cameraCommands==legacyCamera+11;
  noExtra(editor);
  GameActivity.context=TouchLayer.LIVE;GameActivity.kind=2;
  TouchLayer live=new TouchLayer(new android.content.Context(),true);
  live.onTouchEvent(one(0,1700,480));
  live.onTouchEvent(one(2,1680,480));Handler.advance(500);
  live.onTouchEvent(one(2,1100,480));Handler.advance(350);
  live.onTouchEvent(one(1,850,480));
  // Live one-finger travel is nativeTouchPan across 1700 -> 850, not a CS drag.
  assert Math.abs(GameActivity.cameraDx-(panDx+(70f-850f)/2400))<1e-3;
  assert GameActivity.csAnchorX==0&&GameActivity.csDragKey==0&&GameActivity.csClicks==points;
  noExtra(live);
  // CS shares area size and chooser UI, then submits an original fenced
  // point packet. Choosing an object must never emit a raw mouse click/move.
  TouchLayer area=new TouchLayer(new android.content.Context(),true);area.syncContext(TouchLayer.LIVE);
  GameActivity.WorldTarget first=new GameActivity.WorldTarget(800,450,800,450,42,new byte[0]);
  GameActivity.WorldTarget second=new GameActivity.WorldTarget(850,450,850,450,43,new byte[0]);
  GameActivity.worldTargets=new GameActivity.WorldTarget[]{first,second};
  int before=GameActivity.csClicks,rawMoves=GameActivity.moves;
  tap(area,820,450);Handler.advance(50);
  assert GameActivity.csClicks==before&&GameActivity.shownTargets==GameActivity.worldTargets;
  assert GameActivity.pickedRadius==GamePreferences.targetRadius();
  GameActivity.chooseTarget.accept(first);
  assert GameActivity.csClicks==before+1&&GameActivity.csX==800f/2400&&GameActivity.csY==450f/1080;
  assert GameActivity.moves==rawMoves&&GameActivity.clicks==mouse+2;
  tap(area,820,450);Handler.advance(50);GameActivity.confirmTarget=false;
  GameActivity.chooseTarget.accept(second);assert GameActivity.csClicks==before+1;
  GameActivity.confirmTarget=true;
  tap(area,820,450);Handler.advance(50);GameActivity.layoutEpoch++;
  GameActivity.chooseTarget.accept(second);assert GameActivity.csClicks==before+1;
  GameActivity.worldTargets=null;GameActivity.layoutEpoch=0;noExtra(area);
  for(String edition:new String[]{"petstories","lifestories"}){
   GameActivity.context=TouchLayer.BUILD;GameActivity.kind=2;GameActivity.tool=0;GameActivity.generation++;
   TouchLayer editing=new TouchLayer(new android.content.Context(),true);editing.syncContext(TouchLayer.BUILD);
   GameActivity.worldTargets=new GameActivity.WorldTarget[]{first,second};int editsBefore=GameActivity.csClicks;
   tap(editing,820,450);Handler.advance(50);assert GameActivity.shownTargets==GameActivity.worldTargets;
   GameActivity.generation++;GameActivity.chooseTarget.accept(first);
   assert GameActivity.csClicks==editsBefore:edition+" unknown-kind tool nonce invalidates chooser";
   GameActivity.worldTargets=null;noExtra(editing);
  }
 }
 static void touchUx(){
  TouchLayer t=layer(128,1,0);GameActivity.events.clear();GameActivity.pickX=.5f;GameActivity.pickY=.5f;
  tap(t,1000,500);Handler.advance(50);
  assert GameActivity.events.contains("button:true:1200:540"):GameActivity.events;
  clean();GameActivity.pickX=GameActivity.pickY=-1;noExtra(t);
  t=layer(128,1|512,0);GameActivity.pickX=.5f;GameActivity.pickY=.5f;int swipeBefore=GameActivity.scrolls;
  t.onTouchEvent(one(0,1000,500));t.onTouchEvent(one(2,1000,610));t.onTouchEvent(one(1,1000,610));
  assert GameActivity.scrolls>swipeBefore&&GameActivity.scrollX==1000f/2400&&GameActivity.scrollY==500f/1080;
  GameActivity.pickX=GameActivity.pickY=-1;noExtra(t);
  for(int kind:new int[]{9,41}){
   t=layer(128,kind,0);android.view.VelocityTracker.vy=-2400;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,400));t.onTouchEvent(one(1,600,400));
   int before=GameActivity.flings;Handler.advance(32);assert GameActivity.flings>before;
   int clicks=GameActivity.clicks;before=GameActivity.flings;
   tap(t,600,400);Handler.advance(1000);
   assert GameActivity.flings==before&&GameActivity.clicks==clicks:"stop contact must not click";
   tap(t,600,400);Handler.advance(50);assert GameActivity.clicks==clicks+1;clean();noExtra(t);
  }
  for(int cancel=0;cancel<5;++cancel){
   t=layer(128,9,0);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,400));t.onTouchEvent(one(1,600,400));
   int before=GameActivity.flings;
   if(cancel==0)GameActivity.layoutEpoch++;if(cancel==1)GameActivity.context|=1;
   if(cancel==2)t.setBlocked(true);if(cancel==3)t.releaseLocal();if(cancel==4)t.onTouchEvent(one(3,600,400));
   Handler.advance(1000);assert GameActivity.flings==before;noExtra(t);
  }
  for(int kind:new int[]{513,257,13}){
   t=layer(128,kind,0);int before=GameActivity.flings;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,400));t.onTouchEvent(one(1,600,400));
   Handler.advance(250);assert GameActivity.flings==before;noExtra(t);
  }
  android.view.VelocityTracker.vy=0;
  GameActivity.swipeFeedback=0;t=layer(128,513,0);t.pollCommands();
  android.graphics.Canvas c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText==null;
  GameActivity.swipeFeedback=(1L<<44)|(2L<<40)|(5L<<36)|(3L<<32)|0x80000000L;
  t.pollCommands();t.onDraw(c);assert c.drawnText.equals("Увлечения · 3/5"):c.drawnText;
  GameActivity.swipeFeedback=(3L<<44)|(4L<<40)|(6L<<36)|(2L<<32)|0x8C6B0001L;
  t.pollCommands();t.onDraw(c);assert c.drawnText.equals("Голова · 2/6"):c.drawnText;
  GameActivity.context|=1024;t.syncContext(GameActivity.context);t.pollCommands();
  c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText.equals("Голова · 2/6");
  Handler.advance(500);t.releaseAll();c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText.equals("Голова · 2/6");
  Handler.advance(901);c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText==null;
  GameActivity.context=128;t.syncContext(GameActivity.context);
  GameActivity.swipeFeedback=(2L<<44)|(4L<<40)|(6L<<36)|(4L<<32)|0x8C6B0005L;
  t.pollCommands();t.onDraw(c);assert c.drawnText.equals("Косметика · 4/6"):c.drawnText;
  Handler.advance(1401);c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText==null;noExtra(t);
  // The rewards tab reports Buy, and the context is empty while the HUD changes size. The caption of the swipe to it
  // or from it stays through that; every other change of context still removes it.
  int sequence=8;
  for(long[] step:new long[][]{{0x8B85BA4EL,TouchLayer.LIVE,TouchLayer.BUY},{0x47DEFBF2L,TouchLayer.BUY,TouchLayer.LIVE}})
   for(long end:new long[]{step[1],TouchLayer.BUILD,TouchLayer.TOWN,TouchLayer.OPTIONS|step[2]}){
    GameActivity.swipeFeedback=0;t=layer((int)step[1],513,0);t.pollCommands();
    GameActivity.swipeFeedback=((long)++sequence<<44)|(1L<<40)|(5L<<36)|(5L<<32)|step[0];t.pollCommands();
    for(long now:new long[]{step[1],0,step[2],0,step[2]}){
     t.syncContext((int)now);t.pollCommands();c=new android.graphics.Canvas();t.onDraw(c);
     assert c.drawnText!=null&&c.drawnText.endsWith("5/5"):now;
    }
    t.syncContext((int)end);t.pollCommands();c=new android.graphics.Canvas();t.onDraw(c);
    assert c.drawnText==null:"caption outlived the change to "+end;t.releaseAll();
   }
  GameActivity.swipeFeedback=0;t=layer(TouchLayer.LIVE,513,0);t.pollCommands();
  GameActivity.swipeFeedback=((long)++sequence<<44)|(2L<<40)|(5L<<36)|(3L<<32)|0x80000000L;t.pollCommands();t.syncContext(TouchLayer.BUY);
  c=new android.graphics.Canvas();t.onDraw(c);assert c.drawnText==null;GameActivity.swipeFeedback=0;noExtra(t);
 }
 static void tapsAndMenus(){
  for(int kind:new int[]{1,2})for(int motion=0;motion<4;motion++){
   TouchLayer t=layer(128,kind,1);int clicks=GameActivity.clicks;t.onTouchEvent(one(0,600,500));
   if(motion==0)t.onTouchEvent(one(1,640,500));
   if(motion==1){t.onTouchEvent(one(2,601,500).withHistory(new float[][]{{640}},new float[][]{{500}}));t.onTouchEvent(one(1,600,500));}
   if(motion==2)t.onTouchEvent(one(1,600,500).withHistory(new float[][]{{640}},new float[][]{{500}}));
   if(motion==3){Handler.block(500);t.onTouchEvent(one(1,600,500));}
   clean();assert GameActivity.clicks==clicks:"release displacement, batched excursions and delayed long contacts are not taps";noExtra(t);
  }
  TouchLayer t=layer(128,2,1);GameActivity.events.clear();tap(t,600,500);Handler.advance(50);assert GameActivity.mouse;
  GameActivity.tool=0;GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());
  assert GameActivity.mouse&&GameActivity.events.stream().noneMatch(s->escaped(s)):"opening an action menu must not cancel its own tap";
  clean();assert GameActivity.events.stream().noneMatch(s->escaped(s));
  t=layer(129,1,1);tap(t,600,500);Handler.advance(50);int moves=GameActivity.moves;
  GameActivity.context=128;clean();assert GameActivity.moves==moves:"closing a dialog must not issue a held mouse move into the world";
  for(int change=0;change<3;change++){
   t=layer(128,1,1);int clicks=GameActivity.clicks;tap(t,600,500);
   if(change==0)GameActivity.layoutEpoch++;if(change==1)GameActivity.gameSize++;if(change==2)android.view.View.width--;
   clean();assert GameActivity.clicks==clicks;android.view.View.width=2400;GameActivity.gameSize=(1080L<<32)|2400;
  }
  t=layer(256,2,2);GameActivity.rewards=true;GameActivity.events.clear();t.cancelObjectPreview();
  assert GameActivity.events.contains("key:27:true")&&!GameActivity.events.contains("key:72:true");clean();GameActivity.rewards=false;
  t=layer(128,1|256|1024|(1<<11),1);android.graphics.Canvas canvas=new android.graphics.Canvas();
  t.onDraw(canvas);assert canvas.circles==0;
  t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,520,500));t.onDraw(canvas);assert canvas.circles==4;
  t.onTouchEvent(one(1,520,500));canvas.circles=0;t.onDraw(canvas);assert canvas.circles==0;noExtra(t);
  t.onSizeChanged(2400,1080,2400,1080);assert t.exclusions.size()==1&&t.exclusions.get(0).right==2400&&t.exclusions.get(0).bottom==1080;
  GamePreferences.hintShown=false;GameActivity a=new GameActivity();GameActivity.active=a;a.firstFrame=true;GameActivity.context=64;
  a.showTimeHint();assert a.settingsDialog==null&&!GamePreferences.hintShown;
  GameActivity.context=128;a.showTimeHint();assert a.settingsDialog!=null&&GamePreferences.hintShown;
  android.app.AlertDialog hint=a.settingsDialog;a.showTimeHint();assert a.settingsDialog==hint;
  hint.dismiss();a.showTimeHint();assert a.settingsDialog==null;
  a=new GameActivity();GameActivity.active=a;a.firstFrame=true;a.showTimeHint();assert a.settingsDialog==null;
  int notices=GameActivity.notices;
  a.showFloorHint();assert GameActivity.notices==notices&&!GamePreferences.floorHintShown();
  GameActivity.floorButtonUsed=true;GameActivity.context=TouchLayer.MODAL|TouchLayer.LIVE;
  a.showFloorHint();assert GameActivity.notices==notices&&!GamePreferences.floorHintShown();
  GameActivity.context=TouchLayer.BUILD;a.showFloorHint();a.showFloorHint();
  assert GameActivity.notices==notices+1&&GamePreferences.floorHintShown();
  assert GameActivity.lastNotice.equals(GameActivity.text(R.string.floor_swipe_hint));
  // The seven tabs of the hair step, 4CB80000..06 in the UI scripts: the first is hair, the last the full face.
  int[] faceTabs={R.string.swipe_hair,R.string.swipe_brows,R.string.swipe_eyes,R.string.swipe_nose,R.string.swipe_mouth,R.string.swipe_chin,R.string.swipe_full_face};
  try{java.lang.reflect.Method label=TouchLayer.class.getDeclaredMethod("swipeLabel",long.class);label.setAccessible(true);
  for(int n=0;n<8;n++)assert java.util.Objects.equals(label.invoke(null,5L<<40|0x4CB80000L+n),n<7?GameActivity.text(faceTabs[n]):null):n;
  // A pet's steps, 8C6B0000..06 in the UI scripts; 02 is "Choose a Coat Pattern", 04 "Coat Colors and Markings".
  int[] petTabs={R.string.swipe_basics,R.string.swipe_breed,R.string.swipe_coat,R.string.swipe_collar,R.string.swipe_coat,R.string.swipe_body,R.string.swipe_personality};
  for(int n=0;n<7;n++)assert GameActivity.text(petTabs[n]).equals(label.invoke(null,7L<<40|0x8C6B0000L+n)):n;}catch(ReflectiveOperationException e){throw new AssertionError(e);}
  GameActivity.floorButtonUsed=false;GameActivity.context=TouchLayer.LIVE;
  GameActivity.active=null;noExtra(t);
 }
 static void navigationMouseMoves(){
  for(int[] state:new int[][]{{64,0},{128,0},{128,1},{256,1},{512,1}}){
   TouchLayer t=layer(state[0],2,state[1]);int warps=GameActivity.warps,moves=GameActivity.moves;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));t.onTouchEvent(one(1,800,550));clean();
   assert GameActivity.warps==warps&&GameActivity.moves==moves:"navigation must not synthesize PC mouse motion";
   t=layer(state[0],2,state[1]);warps=GameActivity.warps;moves=GameActivity.moves;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,1000,500));
   t.onTouchEvent(two(2,0,650,550,1200,700));t.onTouchEvent(two(6,1,650,550,1200,700));
   t.onTouchEvent(one(2,700,600));t.onTouchEvent(one(1,700,600));clean();
   assert GameActivity.warps==warps&&GameActivity.moves==moves:"navigation pair and remaining finger retain explicit camera coordinates";
   t=layer(state[0],2,state[1]);warps=GameActivity.warps;int clicks=GameActivity.clicks;GameActivity.events.clear();
   tap(t,600,500);clean();
   assert GameActivity.warps==warps&&GameActivity.clicks==clicks+1;
   assert GameActivity.events.indexOf("move:600:500")>=0;
   assert GameActivity.events.indexOf("move:600:500")<GameActivity.events.indexOf("button:true:600:500"):"ordinary world click still positions its real target before pressing";
  }
  TouchLayer held=layer(128,2,1);int warps=GameActivity.warps,moves=GameActivity.moves,clicks=GameActivity.clicks;
  held.onTouchEvent(one(0,600,500));Handler.advance(451);held.onTouchEvent(one(2,850,550));held.onTouchEvent(one(1,850,550));clean();
  assert GameActivity.warps==warps&&GameActivity.moves==moves&&GameActivity.clicks==clicks:"pan after world hold remains mouse-motion free";
  for(int[] state:new int[][]{{4,2,0},{128,1,1},{256,2,2},{512,2,3},{256,2,6}}){
   TouchLayer t=layer(state[0],state[1],state[2]);warps=GameActivity.warps;t.onTouchEvent(one(0,600,500));
   assert GameActivity.warps==warps+1:"CAS, UI, preview and non-navigation tools keep initial native mouse positioning";
   noExtra(t);
  }
  for(int[] state:new int[][]{{4,0},{256,2},{512,3}}){
   TouchLayer t=layer(state[0],2,state[1]);warps=GameActivity.warps;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,1000,500));
   assert GameActivity.warps==warps+2:"CAS and selected build-tool camera pairs keep their original warp";
   noExtra(t);
  }
 }
 static void cameraContacts(){
  TouchLayer t=layer(128,2,1);GameActivity.contactEvents.clear();
  t.onTouchEvent(one(0,600,500));assert GameActivity.cameraContact;
  assert GameActivity.contactEvents.get(0).equals("contact:true")&&GameActivity.contactEvents.get(1).equals("pick:true"):"protect the first owner hit fence";
  t.onTouchEvent(one(1,600,500));assert !GameActivity.cameraContact;clean();
  assert !GameActivity.contactEvents.contains("move:true")&&!GameActivity.contactEvents.contains("button:true"):"normal interaction runs after contact clears";
  t=layer(128,2,1);t.onTouchEvent(one(0,600,500));Handler.advance(451);assert GameActivity.cameraContact;
  t.onTouchEvent(one(2,850,550));assert GameActivity.cameraContact;t.onTouchEvent(one(1,850,550));assert !GameActivity.cameraContact;noExtra(t);
  for(int cancel=0;cancel<9;cancel++){
   t=layer(128,2,1);t.onTouchEvent(one(0,600,500));assert GameActivity.cameraContact;
   if(cancel==0)t.onTouchEvent(one(3,600,500));if(cancel==1)t.setBlocked(true);if(cancel==2)t.syncContext(2);
   if(cancel==3){GameActivity.tool=2;GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());}
   if(cancel==4)t.onSizeChanged(2400,1080,2400,1080);if(cancel==5)t.onDetachedFromWindow();if(cancel==6)t.releaseAll();if(cancel==7)t.back();if(cancel==8)t.syncContext(128|1024);
   assert !GameActivity.cameraContact:"cancel/context/tool/lifecycle clears contact";noExtra(t);
  }
  t=layer(128,2,1);t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,1000,500));assert GameActivity.cameraContact;
  t.onTouchEvent(two(2,0,650,550,1200,700));t.onTouchEvent(two(6,1,650,550,1200,700));assert GameActivity.cameraContact;
  t.onTouchEvent(one(2,700,600));assert GameActivity.cameraContact;t.onTouchEvent(one(1,700,600));assert !GameActivity.cameraContact;noExtra(t);
  t=layer(128,2,1);GameActivity.hitAt=(x,y)->x<.3?2:1;t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,1000,500));
  assert GameActivity.cameraContact:"a world finger and a HUD finger pinch the camera";
  int pinch=GameActivity.cameraCommands,pinchClicks=GameActivity.clicks;t.onTouchEvent(two(2,0,560,500,1200,500));assert GameActivity.cameraCommands>pinch;
  t.onTouchEvent(two(6,1,560,500,1200,500));t.onTouchEvent(one(1,560,500));assert GameActivity.clicks==pinchClicks&&!GameActivity.cameraContact;noExtra(t);
  // The pinch starts over the HUD (wants strip): the cursor leaves it for the world finger, nothing is pressed.
  t=layer(128,2,1);GameActivity.hitAt=(x,y)->x<.3?2:1;GameActivity.events.clear();t.onTouchEvent(one(0,1000,500));assert !GameActivity.cameraContact;
  pinch=GameActivity.cameraCommands;t.onTouchEvent(two(5,1,1000,500,600,500));assert GameActivity.cameraContact;
  assert GameActivity.events.contains("move:600:500"):GameActivity.events;
  t.onTouchEvent(two(2,0,1100,500,500,500));assert GameActivity.cameraCommands>pinch;
  t.onTouchEvent(two(6,1,1100,500,500,500));t.onTouchEvent(one(1,1100,500));Handler.advance(500);
  assert GameActivity.clicks==pinchClicks&&!GameActivity.events.contains("right:true")&&!GameActivity.cameraContact:GameActivity.events;noExtra(t);
  // The Live HUD's transparent container (PAN_BACKGROUND) over the lot counts as world for the second finger too.
  for(int first=0;first<2;first++){
   t=layer(128,2,1);GameActivity.hitAt=(x,y)->x<.3?2:1|8192;float a=first==0?600:1000,b=first==0?1000:1100;
   int warped=GameActivity.warps;t.onTouchEvent(one(0,a,500));assert first==0||GameActivity.warps==warped:"no hover on the container (its tooltip would stay)";
   pinch=GameActivity.cameraCommands;t.onTouchEvent(two(5,1,a,500,b,700));assert GameActivity.cameraContact:"container finger "+first;
   t.onTouchEvent(two(2,0,a-80,500,b+150,800));assert GameActivity.cameraCommands>pinch;
   t.onTouchEvent(two(6,1,a-80,500,b+150,800));t.onTouchEvent(one(1,a-80,500));assert GameActivity.clicks==pinchClicks;noExtra(t);
  }
  // A real HUD button under both fingers is not a pinch.
  t=layer(128,1,1);t.onTouchEvent(one(0,1000,500));pinch=GameActivity.cameraCommands;t.onTouchEvent(two(5,1,1000,500,1300,500));
  t.onTouchEvent(two(2,0,900,500,1400,500));assert GameActivity.cameraCommands==pinch&&!GameActivity.cameraContact;noExtra(t);
  // A HUD finger that already pressed (long press) keeps its own gesture.
  t=layer(128,2,1);GameActivity.hitAt=(x,y)->x<.3?2:1;t.onTouchEvent(one(0,1000,500));Handler.advance(451);pinch=GameActivity.cameraCommands;
  t.onTouchEvent(two(5,1,1000,500,600,500));t.onTouchEvent(two(2,0,1100,500,500,500));assert !GameActivity.cameraContact&&GameActivity.cameraCommands==pinch;noExtra(t);
  // Modal UI (an open pie menu) never pinches.
  t=layer(1|128,2,1);GameActivity.hitAt=(x,y)->x<.3?2:1;t.onTouchEvent(one(0,1000,500));pinch=GameActivity.cameraCommands;
  t.onTouchEvent(two(5,1,1000,500,600,500));t.onTouchEvent(two(2,0,1100,500,500,500));assert GameActivity.cameraCommands==pinch;noExtra(t);
  t=layer(128,1,1);GameActivity.contactEvents.clear();t.onTouchEvent(one(0,600,500));assert !GameActivity.cameraContact;
  assert GameActivity.contactEvents.contains("pick:true")&&GameActivity.contactEvents.contains("warp:false");noExtra(t);
  TouchLayer old=layer(128,2,1);old.onTouchEvent(one(0,600,500));old.releaseAll();old.releaseLocal();
  TouchLayer current=layer(128,2,1);current.onTouchEvent(one(0,600,500));GameActivity.contactEvents.clear();old.releaseAll();old.releaseLocal();
  assert GameActivity.cameraContact&&GameActivity.contactEvents.isEmpty():"retired layers cannot clear a new owner";noExtra(current);
  for(int rollover=0;rollover<2;rollover++){
   t=layer(128,2,1);t.onTouchEvent(one(0,600,500));assert GameActivity.cameraContact;
   if(rollover==0)GameActivity.generation++;else GameActivity.onPick=()->GameActivity.generation++;
   int pans=GameActivity.cameraCommands;t.onTouchEvent(one(0,700,550));assert GameActivity.cameraContact;
   t.onTouchEvent(one(2,850,600));assert GameActivity.cameraCommands>pans;
   t.onTouchEvent(one(1,850,600));assert !GameActivity.cameraContact:"interrupted DOWN/token rollover must retain a consumable stream";noExtra(t);
  }
  t=layer(128,2,1);t.onTouchEvent(one(0,600,500));final TouchLayer blockDuringPick=t;
  GameActivity.onPick=()->blockDuringPick.setBlocked(true);t.onTouchEvent(one(0,700,550));assert !GameActivity.cameraContact;noExtra(t);
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.cameraContact=true;GameActivity.contactEvents.clear();a.onResume();
  assert !GameActivity.cameraContact&&GameActivity.contactEvents.indexOf("contact:false")<GameActivity.contactEvents.indexOf("pause:false:false");a.onDestroy();GameActivity.active=null;
 }
 static void world(){
  tapsAndMenus();
  TouchLayer cheat=layer(128,2,1);cheat.testingCheats(true);GameActivity.testingCheatsEnabled=true;
  GameActivity.events.clear();tap(cheat,600,500);Handler.advance(50);
  assert GameActivity.mouse&&GameActivity.keys[0xA0];
  assert GameActivity.events.indexOf("key:160:true")<GameActivity.events.indexOf("button:true:600:500");
  Handler.advance(90);
  assert !GameActivity.mouse&&GameActivity.keys[0xA0]:"shift must still be down after the click";
  clean();assert GameActivity.events.indexOf("button:false:600:500")<GameActivity.events.indexOf("key:160:false");
  tap(cheat,600,500);Handler.advance(50);cheat.releaseAll();assert !GameActivity.mouse&&!GameActivity.keys[0xA0];
  GameActivity.testingCheatsEnabled=false;tap(cheat,600,500);Handler.advance(50);
  assert GameActivity.mouse&&!GameActivity.keys[0xA0];noExtra(cheat);
  TouchLayer targets=layer(128,2,1);int clicksBeforeChoice=GameActivity.clicks;
  GameActivity.WorldTarget first=new GameActivity.WorldTarget(593,497,500,420,11,new byte[0]);
  GameActivity.WorldTarget second=new GameActivity.WorldTarget(611,505,650,560,22,new byte[0]);
  GameActivity.WorldTarget ground=new GameActivity.WorldTarget(600,500,600,500,-1,new byte[0]);
  GameActivity.worldTargets=new GameActivity.WorldTarget[]{first,second,ground};
  tap(targets,600,500);clean();
  assert GameActivity.clicks==clicksBeforeChoice&&GameActivity.shownTargets.length==3;
  GameActivity.events.clear();GameActivity.chooseTarget.accept(second);
  assert GameActivity.events.contains("button:true:611:505")&&GameActivity.events.contains("button:false:611:505")&&!GameActivity.mouse;
  GameActivity.testingCheatsEnabled=true;targets.testingCheats(true);
  tap(targets,600,500);clean();GameActivity.chooseTarget.accept(first);
  assert GameActivity.mouse&&GameActivity.keys[0xA0];clean();GameActivity.testingCheatsEnabled=false;
  int selected=GameActivity.clicks;
  tap(targets,600,500);clean();GameActivity.confirmTarget=false;GameActivity.chooseTarget.accept(first);
  assert GameActivity.clicks==selected;GameActivity.confirmTarget=true;
  tap(targets,600,500);clean();GameActivity.layoutEpoch++;GameActivity.chooseTarget.accept(ground);
  assert GameActivity.clicks==selected;noExtra(targets);GameActivity.worldTargets=null;
  GameActivity.WorldTarget counter=new GameActivity.WorldTarget(600,500,600,500,31,new byte[0]);
  GameActivity.WorldTarget plate=new GameActivity.WorldTarget(610,505,640,520,32,new byte[0]);
  for(int mode:new int[]{256,512}){
   int tool=mode==256?1:5;
   TouchLayer buy=layer(mode,2,tool);buy.syncToolToken(GameActivity.nativeTouchToolToken());
   buy.testingCheats(true);GameActivity.testingCheatsEnabled=true;
   GameActivity.worldTargets=new GameActivity.WorldTarget[]{plate};
   int queries=GameActivity.targetQueries;GameActivity.events.clear();
   tap(buy,600,500);Handler.advance(50);
   if(GameActivity.targetQueries!=queries+1||!GameActivity.events.contains("move:610:505"))
    throw new AssertionError("buy "+mode+" q="+GameActivity.targetQueries+"/"+queries+" "+GameActivity.events+" shift="+GameActivity.keys[0xA0]);
   assert GameActivity.events.contains("button:true:610:505")&&!GameActivity.keys[0xA0];
   clean();GameActivity.testingCheatsEnabled=false;
   if(tool==1){
    GameActivity.tool=2;buy.syncToolToken(GameActivity.nativeTouchToolToken());
    assert buy.canUseObjectPreview();
    buy.rotateObjectPreview();
    assert Math.abs(GameActivity.rotateX-610f/2400f)<.0001f&&Math.abs(GameActivity.rotateY-505f/1080f)<.0001f;
   }
   noExtra(buy);
   buy=layer(mode,2,tool);buy.syncToolToken(GameActivity.nativeTouchToolToken());
   GameActivity.worldTargets=new GameActivity.WorldTarget[]{counter,plate};
   queries=GameActivity.targetQueries;int clicks=GameActivity.clicks;
   tap(buy,600,500);clean();
   assert GameActivity.targetQueries==queries+1&&GameActivity.clicks==clicks&&GameActivity.shownTargets.length==2;
   GameActivity.context=2;buy.syncContext(2);GameActivity.chooseTarget.accept(plate);
   assert GameActivity.clicks==clicks;
   buy=layer(mode,2,tool);buy.syncToolToken(GameActivity.nativeTouchToolToken());
   tap(buy,600,500);clean();GameActivity.tool=tool==1?5:1;buy.syncToolToken(GameActivity.nativeTouchToolToken());
   GameActivity.chooseTarget.accept(plate);assert GameActivity.clicks==clicks;
   buy=layer(mode,2,tool);buy.syncToolToken(GameActivity.nativeTouchToolToken());
   tap(buy,600,500);clean();GameActivity.layoutEpoch++;GameActivity.chooseTarget.accept(plate);
   assert GameActivity.clicks==clicks;noExtra(buy);
  }
  TouchLayer held=layer(256,2,2);held.syncToolToken(GameActivity.nativeTouchToolToken());
  GameActivity.worldTargets=new GameActivity.WorldTarget[]{plate};
  int queries=GameActivity.targetQueries;GameActivity.events.clear();
  tap(held,600,500);Handler.advance(50);
  assert GameActivity.targetQueries==queries&&held.canUseObjectPreview()&&!GameActivity.mouse;
  held.placeObjectPreview();Handler.advance(50);
  assert GameActivity.targetQueries==queries&&GameActivity.events.contains("button:true:600:500");
  noExtra(held);GameActivity.worldTargets=null;GameActivity.layoutEpoch=0;GameActivity.context=128;
  for(int mode:new int[]{2,66,3,1026,4,64}){
   TouchLayer back=layer(mode,1,0);GameActivity.events.clear();back.back();
   // In the town and in Create-a-Sim Back asks once for a button that closes the drawer, then sends its key.
   if(mode==66||mode==64||mode==4)assert GameActivity.events.remove(0).equals("pick")&&!GameActivity.events.contains("pick"):GameActivity.events;
   int expected=mode==2?0x70:27;assert GameActivity.events.get(0).equals("key:"+expected+":true");
   Handler.advance(89);assert GameActivity.keys[expected];Handler.advance(1);assert !GameActivity.keys[expected];noExtra(back);
  }
  for(int mode:new int[]{64,128,256,512}){
   TouchLayer previous=layer(mode,1,0);GameActivity.context=2;previous.syncContext(2);
   TouchLayer back=layer(2,1,0);back.takePendingCommand(previous);GameActivity.events.clear();back.back();
   int expected=mode==64?27:mode==256?0x71:mode==512?0x72:0x70;
   assert GameActivity.events.get(0).equals("key:"+expected+":true");noExtra(back);noExtra(previous);
  }
  TouchLayer t=layer(64,2,0);int clicks=GameActivity.clicks;tap(t,600,500);assert GameActivity.clicks==clicks;Handler.advance(50);assert GameActivity.mouse;Handler.advance(89);assert GameActivity.mouse;Handler.advance(1);assert !GameActivity.mouse&&GameActivity.clicks==clicks+1;noExtra(t);
  t=layer(64,2,7);clicks=GameActivity.clicks;int pans=GameActivity.cameraCommands;
  t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));t.onTouchEvent(one(1,850,560));clean();
  assert GameActivity.clicks==clicks&&GameActivity.cameraCommands==pans&&GameActivity.events.contains("move:850:560");
  t.rotateObjectPreview();assert GameActivity.keys[0xBC];clean();
  tap(t,850,560);clean();assert GameActivity.clicks==clicks+1;noExtra(t);
  assert t.canPlaceTownLot()&&t.canCancelTownLot();
  GameActivity.x=.4f;GameActivity.y=.5f;GameActivity.events.clear();int clears=GameActivity.catalogClears;int moves=GameActivity.moves;
  t.placeTownLot();assert GameActivity.clicks==clicks+2&&GameActivity.events.contains("button:true:960:540")&&GameActivity.moves==moves&&GameActivity.catalogClears==clears;
  Handler.advance(89);assert GameActivity.mouse;Handler.advance(1);assert !GameActivity.mouse&&t.canPlaceTownLot();
  t.onTouchEvent(one(0,600,500));assert !t.canPlaceTownLot()&&!t.canCancelTownLot();
  t.placeTownLot();t.cancelTownLot();assert GameActivity.clicks==clicks+2&&GameActivity.events.stream().noneMatch(s->s.equals("key:27:true"));
  t.onTouchEvent(one(1,600,500));clean();
  GameActivity.events.clear();clears=GameActivity.catalogClears;t.cancelTownLot();
  assert GameActivity.events.get(0).equals("key:27:true")&&GameActivity.catalogClears==clears&&GameActivity.events.stream().noneMatch(s->s.equals("catalog-clear"));
  Handler.advance(90);assert GameActivity.events.contains("key:27:false");noExtra(t);
  // A second Place during the 90ms press does nothing. Cancel, or a new hold, retires that Click; its release cannot lift the later button.
  GameActivity.x=.4f;GameActivity.y=.5f;GameActivity.events.clear();int once=GameActivity.clicks;int moved=GameActivity.moves;
  t.placeTownLot();t.placeTownLot();
  assert GameActivity.clicks==once+1&&GameActivity.mouse&&GameActivity.moves==moved&&!t.canPlaceTownLot()&&t.canCancelTownLot();
  t.cancelTownLot();assert !GameActivity.mouse&&GameActivity.clicks==once+1&&GameActivity.events.contains("key:27:true");
  Handler.advance(200);assert !GameActivity.mouse&&!GameActivity.keys[27];
  t.placeTownLot();GameActivity.kind=1|4;
  t.onTouchEvent(one(0,400,400));t.onTouchEvent(one(2,520,400));assert GameActivity.mouse;
  Handler.advance(200);assert GameActivity.mouse;
  t.onTouchEvent(one(1,520,400));assert !GameActivity.mouse;GameActivity.kind=2;noExtra(t);
  TouchLayer buyLot=layer(256,2,2);clicks=GameActivity.clicks;buyLot.placeTownLot();buyLot.cancelTownLot();assert GameActivity.clicks==clicks;noExtra(buyLot);
  t=layer(512,2,0);clicks=GameActivity.clicks;tap(t,600,500);clean();assert GameActivity.clicks==clicks;
  t=layer(512,0,3);tap(t,600,500);clean();assert GameActivity.clicks==clicks;
  t=layer(0,1,0);tap(t,600,500);clean();assert GameActivity.clicks==clicks+1;noExtra(t);
  t=layer(128,2,1);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert !GameActivity.mouse;assert GameActivity.cameraCommands>0&&!GameActivity.keys[0x25];t.onTouchEvent(one(1,800,550));clean();
  // A tool change published while the prepress fence waits suppresses the old world click.
  t=layer(512,2,1);clicks=GameActivity.clicks;tap(t,600,500);GameActivity.onPick=()->{GameActivity.tool=2;GameActivity.generation++;};clean();assert GameActivity.clicks==clicks;
 }
 static void targetMenu(){
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=128;a.touch=layer(128,2,1);
  GameActivity.WorldTarget object=new GameActivity.WorldTarget(600,500,650,450,22,new byte[0]);
  GameActivity.WorldTarget ground=new GameActivity.WorldTarget(615,510,615,510,-1,new byte[0]);
  GameActivity.WorldTarget[] targets={object,ground},selected={null};
  boolean[] current={true};
  GameActivity.actualChooseWorldTarget(targets,GameActivity.gameSize,()->current[0],target->selected[0]=target);
  WorldTargetMenu first=a.targetMenu;
  assert a.root.children.contains(first)&&first.isCurrent();
  int clicks=GameActivity.clicks;tap(a.touch,400,300);clean();assert GameActivity.clicks==clicks;
  first.click.click(first);assert a.targetMenu==null&&selected[0]==null&&!a.root.children.contains(first);
  GameActivity.actualChooseWorldTarget(targets,GameActivity.gameSize,()->current[0],target->selected[0]=target);
  WorldTargetMenu second=a.targetMenu;first.pick(ground);assert a.targetMenu==second&&selected[0]==null;
  second.pick(object);assert selected[0]==object&&a.targetMenu==null;
  GameActivity.actualChooseWorldTarget(targets,GameActivity.gameSize,()->current[0],target->selected[0]=target);
  current[0]=false;a.targetMenu.pick(ground);assert selected[0]==object&&a.targetMenu==null;
  current[0]=true;GameActivity.actualChooseWorldTarget(targets,GameActivity.gameSize,()->current[0],target->selected[0]=target);
  a.onBackPressed();assert a.targetMenu==null&&selected[0]==object;
  a.onDestroy();GameActivity.active=null;
 }
 static void directTools(){
  for(int mode:new int[]{256,512})for(int tool:new int[]{2,3,4,5,6}){
   TouchLayer cancel=layer(mode,2,tool);GameActivity.events.clear();int clicks=GameActivity.clicks;cancel.back();
   assert GameActivity.events.get(0).equals("key:"+72+":true");clean();
   assert GameActivity.events.contains("key:"+72+":false")&&GameActivity.clicks==clicks;
  }
  for(int blocked:new int[]{1,2,8,16,32,1024}){
   TouchLayer cancel=layer(512|blocked,1,3);GameActivity.events.clear();cancel.back();
   assert GameActivity.events.stream().noneMatch(e->e.equals("key:72:true"));clean();
  }
  TouchLayer t=layer(512,2,3);GameActivity.events.clear();t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert GameActivity.mouse;
  assert GameActivity.events.indexOf("button:true:600:500")>=0;assert GameActivity.events.get(GameActivity.events.size()-1).equals("move:800:550");
  t.onTouchEvent(one(1,850,575));assert !GameActivity.mouse;assert GameActivity.events.get(GameActivity.events.size()-1).equals("button:false:850:575");clean();
  t=layer(256,2,8);GameActivity.hitAt=(x,y)->y>.6f?1:2;GameActivity.events.clear();
  t.onTouchEvent(one(0,950,500));t.onTouchEvent(one(2,990,560));assert GameActivity.mouse;
  t.onTouchEvent(one(2,1100,880));t.onTouchEvent(one(1,1100,880));
  assert GameActivity.events.contains("button:true:950:500")&&GameActivity.events.contains("button:false:1100:880");noExtra(t);
  t=layer(512,2,3);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));GameActivity.events.clear();t.onTouchEvent(two(5,1,800,550,1000,550));
  assert GameActivity.events.get(0).equals("key:539:true");assert GameActivity.events.get(1).startsWith("button:false");int clicks=GameActivity.clicks;
  t.onTouchEvent(two(6,0,800,550,1000,550));t.onTouchEvent(event(2,0,new int[]{19},new float[]{1500},new float[]{900}));t.onTouchEvent(event(1,0,new int[]{19},new float[]{1500},new float[]{900}));clean();assert GameActivity.clicks==clicks;
  t=layer(512,2,3);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));GameActivity.events.clear();t.onTouchEvent(one(3,800,550));assert GameActivity.events.get(0).equals("key:539:true");assert GameActivity.events.get(1).startsWith("button:false");int cancelMoves=GameActivity.moves;t.onTouchEvent(one(1,900,600));clean();assert GameActivity.moves==cancelMoves;
  t=layer(512,2,3);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));GameActivity.events.clear();t.back();assert GameActivity.events.get(0).equals("key:539:true");assert GameActivity.events.get(1).startsWith("button:false");clean();assert GameActivity.events.stream().noneMatch(e->e.startsWith("key:72:")||e.startsWith("key:27:")):GameActivity.events;t.back();clean();assert GameActivity.events.contains("key:72:true")&&GameActivity.events.contains("key:72:false");
  t=layer(256,2,2);clicks=GameActivity.clicks;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert GameActivity.clicks==clicks&&!GameActivity.mouse;t.onTouchEvent(one(1,800,550));clean();assert GameActivity.clicks==clicks&&t.canUseObjectPreview();t.placeObjectPreview();clean();assert GameActivity.clicks==clicks+1;
  t=layer(256,2,2);GameActivity.events.clear();clicks=GameActivity.clicks;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));int moves=GameActivity.moves;
  t.onTouchEvent(two(5,1,800,550,1400,800));t.onTouchEvent(two(2,0,900,650,1600,900));t.onTouchEvent(two(6,0,900,650,1600,900));t.onTouchEvent(event(1,0,new int[]{19},new float[]{1600},new float[]{900}));clean();assert GameActivity.clicks==clicks&&GameActivity.moves==moves;assert GameActivity.events.stream().noneMatch(s->s.startsWith("button:"));
  t=layer(256,2,2);clicks=GameActivity.clicks;t.onTouchEvent(one(0,600,500));Handler.advance(451);assert !GameActivity.keys[0xBE];t.onTouchEvent(one(1,600,500));clean();assert GameActivity.clicks==clicks;
  t=layer(512,2,3);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));GameActivity.events.clear();GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());assert !GameActivity.mouse;assert GameActivity.events.get(0).equals("key:539:true");assert GameActivity.events.get(1).startsWith("button:false");int picks=GameActivity.picks;
  t.onTouchEvent(two(5,1,800,550,1200,600));t.onTouchEvent(three(5,2));t.onTouchEvent(one(1,800,550));assert GameActivity.picks==picks;noExtra(t);
  t=layer(4,5,0);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));t.syncContext(0);assert !GameActivity.mouse;picks=GameActivity.picks;t.onTouchEvent(two(5,1,800,550,1200,600));assert GameActivity.picks==picks;noExtra(t);
  // CAS model drag interruption releases only the camera capture, never native Escape/discard.
  t=layer(4|1024,2,0);GameActivity.events.clear();t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,650));assert GameActivity.mouse;assert GameActivity.events.get(GameActivity.events.size()-1).equals("move:800:500");t.onTouchEvent(two(5,1,800,650,1000,650));assert !GameActivity.mouse;assert GameActivity.events.stream().noneMatch(s->escaped(s));noExtra(t);
 }
 static void ui(){
  TouchLayer drag=layer(5,1|4|(8<<18),0);GameActivity.events.clear();
  drag.onTouchEvent(one(0,600,500));drag.onTouchEvent(one(2,1000,650));drag.onTouchEvent(one(1,1000,650));
  assert GameActivity.events.indexOf("button:true:600:500")<GameActivity.events.indexOf("move:608:500");
  assert GameActivity.events.indexOf("move:608:500")<GameActivity.events.indexOf("move:1000:650");
  assert GameActivity.events.get(GameActivity.events.size()-1).equals("button:false:1000:650");noExtra(drag);
  // A relationship panel is a drag source and a grid. The drag wins; the list does not scroll.
  TouchLayer rel=layer(4,1|4|8|(8<<18),0);GameActivity.events.clear();int wheel=GameActivity.wheel;
  rel.onTouchEvent(one(0,600,500));rel.onTouchEvent(one(2,1000,650));rel.onTouchEvent(one(1,1000,650));
  assert GameActivity.events.indexOf("button:true:600:500")<GameActivity.events.indexOf("move:608:500");
  assert GameActivity.events.indexOf("move:608:500")<GameActivity.events.indexOf("move:1000:650");
  assert GameActivity.wheel==wheel&&GameActivity.events.get(GameActivity.events.size()-1).equals("button:false:1000:650");noExtra(rel);
  // A short slide on an enabled button still clicks at the down point. A long slide does not.
  TouchLayer check=layer(4,1|65536,0);GameActivity.events.clear();int clicks=GameActivity.clicks;
  check.onTouchEvent(one(0,600,500));check.onTouchEvent(one(2,620,500));check.onTouchEvent(one(1,620,500));clean();
  assert GameActivity.clicks==clicks+1&&GameActivity.events.contains("button:true:600:500")&&!GameActivity.events.contains("button:true:620:500");
  check=layer(4,1|65536,0);clicks=GameActivity.clicks;GameActivity.events.clear();
  check.onTouchEvent(one(0,600,500));check.onTouchEvent(one(2,680,500));check.onTouchEvent(one(1,680,500));clean();
  assert GameActivity.clicks==clicks&&GameActivity.events.stream().noneMatch(s->s.startsWith("button"));
  check=layer(4,1|8|65536,0);clicks=GameActivity.clicks;GameActivity.events.clear();
  check.onTouchEvent(one(0,600,500));check.onTouchEvent(one(2,620,500));check.onTouchEvent(one(1,620,500));clean();
  assert GameActivity.clicks==clicks&&GameActivity.events.stream().noneMatch(s->s.startsWith("button"));
  for(int lift:new int[]{0,1}){
   TouchLayer t=layer(4,1|4,0);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,650,500));assert GameActivity.mouse;
   t.onTouchEvent(two(5,1,650,500,1000,600));t.onTouchEvent(two(2,0,700,500,1500,900));assert Math.round(GameActivity.x*2400)==700;
   t.onTouchEvent(two(6,lift,700,500,1500,900));if(lift==0){assert !GameActivity.mouse;t.onTouchEvent(event(1,0,new int[]{19},new float[]{1500},new float[]{900}));}else{assert GameActivity.mouse;t.onTouchEvent(one(1,700,500));}clean();
  }
  TouchLayer t=layer(4,1|8,0);clicks=GameActivity.clicks;wheel=GameActivity.wheel;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,600));t.onTouchEvent(one(1,600,600));clean();assert GameActivity.clicks==clicks&&GameActivity.wheel!=wheel;
  t=layer(8|1|1024,1|8|16,0);wheel=GameActivity.wheel;int edits=GameActivity.textRequests;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,400));assert !GameActivity.mouse;t.onTouchEvent(one(1,600,400));clean();assert GameActivity.wheel!=wheel&&GameActivity.textRequests==edits&&GameActivity.clicks==clicks;
  t=layer(4,1|16,0);int requests=GameActivity.textRequests;tap(t,600,500);Handler.advance(139);assert GameActivity.textRequests==requests;Handler.advance(1);assert GameActivity.textRequests==requests+1&&!GameActivity.mouse;
  t=layer(0,17,0);tap(t,600,500);clean();assert GameActivity.textRequests==requests+2;requests=GameActivity.textRequests;
  t=layer(4|1024,1,0);requests=GameActivity.textRequests;t.syncContext(4|1024);Handler.advance(500);assert GameActivity.textRequests==requests;
  t=layer(4,1|16,0);t.onTouchEvent(one(0,600,500));Handler.advance(451);t.onTouchEvent(one(1,600,500));clean();assert GameActivity.textRequests==requests;
  t=layer(4,17,0);tap(t,400,300);final TouchLayer textLayer=t;GameActivity.onTextRequest=()->textLayer.setBlocked(true);int picks=GameActivity.picks,moves=GameActivity.warps;t.onTouchEvent(one(0,800,600));assert GameActivity.picks==picks&&GameActivity.warps==moves;noExtra(t);
  t=layer(0,1,0);GameActivity.events.clear();t.onTouchEvent(one(0,400,300));t.onTouchEvent(one(1,404,300));clean();assert GameActivity.events.contains("button:true:400:300")&&!GameActivity.events.contains("button:true:404:300");
  // Rapid UI pulses finish at captured coordinates exactly once.
  t=layer(0,1,0);GameActivity.events.clear();tap(t,400,300);tap(t,800,600);clean();assert GameActivity.events.contains("button:false:400:300")&&GameActivity.events.contains("button:false:800:600");
 }
 static void objectPreview(){
  GameActivity.rotateReply=2;GameActivity.selectedObject=true;GameActivity.gameSize=(1080L<<32)|2400;
  TouchLayer t=layer(256,2,2);int clicks=GameActivity.clicks,notices=GameActivity.notices;
  assert t.objectControlsVisible()&&t.canCancelObject()&&!t.canUseObjectPreview();
  assert GameActivity.notices==notices;
  t.placeObjectPreview();t.rotateObjectPreview();assert GameActivity.clicks==clicks;
  tap(t,600,500);clean();assert t.canUseObjectPreview()&&GameActivity.clicks==clicks;
  // A button's own screen coordinate never becomes a placement coordinate; repeated clicks do not replay.
  GameActivity.x=.99f;GameActivity.y=.01f;t.placeObjectPreview();t.placeObjectPreview();assert !t.canUseObjectPreview();
  Handler.advance(49);assert GameActivity.clicks==clicks;Handler.advance(1);assert GameActivity.mouse&&GameActivity.clicks==clicks+1;
  assert Math.round(GameActivity.x*2400)==600&&Math.round(GameActivity.y*1080)==500;Handler.advance(90);assert !GameActivity.mouse;
  t.placeObjectPreview();clean();assert GameActivity.clicks==clicks+1;
  t=layer(512,2,2);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,890,610));t.onTouchEvent(one(1,890,610));
  int rotations=GameActivity.rotateCalls;t.rotateObjectPreview();assert GameActivity.rotateCalls==rotations+1;
  assert Math.round(GameActivity.rotateX*2400)==890&&Math.round(GameActivity.rotateY*1080)==610&&t.canUseObjectPreview();
  GameActivity.events.clear();t.cancelObjectPreview();t.cancelObjectPreview();assert !t.canUseObjectPreview();
  assert GameActivity.events.stream().filter(s->s.equals("key:27:true")).count()==1;clean();
  // Every saved owner/layout dimension is checked without waiting for the250ms control poll.
  for(int change=0;change<7;change++){
   t=layer(256,2,2);tap(t,600,500);clicks=GameActivity.clicks;rotations=GameActivity.rotateCalls;
   if(change==0)GameActivity.generation++;if(change==1)GameActivity.context|=1;
   if(change==2)GameActivity.gameSize++;if(change==3)GameActivity.layoutEpoch++;
   if(change==4)android.view.View.width--;if(change==5)android.view.View.height--;if(change==6)GameActivity.tool=1;
   t.placeObjectPreview();t.rotateObjectPreview();clean();assert GameActivity.clicks==clicks&&GameActivity.rotateCalls==rotations&&!t.canUseObjectPreview();
   android.view.View.width=2400;android.view.View.height=1080;GameActivity.gameSize=(1080L<<32)|2400;
  }
  // Reentrant owner changes during button rehit cannot place/rotate the old selection.
  for(int action=0;action<2;action++){
   t=layer(256,2,2);tap(t,600,500);clicks=GameActivity.clicks;rotations=GameActivity.rotateCalls;
   GameActivity.onPick=()->GameActivity.layoutEpoch++;
   if(action==0)t.placeObjectPreview();else t.rotateObjectPreview();clean();
   assert GameActivity.clicks==clicks&&GameActivity.rotateCalls==rotations;
  }
  t=layer(256,2,2);tap(t,600,500);clicks=GameActivity.clicks;t.placeObjectPreview();GameActivity.layoutEpoch++;clean();assert GameActivity.clicks==clicks;
  // A changed layout/mode during the accepted pulse cancels before the balanced UP; never replay it.
  for(int change=0;change<5;change++){
   t=layer(256,2,2);tap(t,600,500);t.placeObjectPreview();Handler.advance(50);assert GameActivity.mouse;GameActivity.events.clear();
   if(change==0)GameActivity.layoutEpoch++;if(change==1)GameActivity.context|=1;if(change==2)GameActivity.gameSize++;
   if(change==3)android.view.View.width--;if(change==4)android.view.View.height--;
   Handler.advance(90);assert !GameActivity.mouse&&GameActivity.events.get(0).equals("key:539:true")&&GameActivity.events.get(1).startsWith("button:false");
   clean();android.view.View.width=2400;android.view.View.height=1080;GameActivity.gameSize=(1080L<<32)|2400;
  }
  // Original placement finalizes on UP: any earlier semantic tool change cancels before the balanced UP.
  t=layer(256,2,2);tap(t,600,500);t.placeObjectPreview();Handler.advance(50);GameActivity.tool=1;GameActivity.events.clear();t.syncToolToken(GameActivity.nativeTouchToolToken());
  assert !GameActivity.mouse&&GameActivity.events.get(0).equals("key:539:true")&&GameActivity.events.get(1).startsWith("button:false");Handler.advance(90);clean();
  // A replaced tool generation likewise cancels before UP.
  t=layer(256,2,2);tap(t,600,500);t.placeObjectPreview();Handler.advance(50);GameActivity.tool=1;GameActivity.generation++;GameActivity.events.clear();t.syncToolToken(GameActivity.nativeTouchToolToken());
  assert !GameActivity.mouse&&GameActivity.events.get(0).equals("key:539:true")&&GameActivity.events.get(1).startsWith("button:false");clean();
  // A new UI tap, camera gesture, cancellation or lifecycle transition consumes the old preview.
  for(int change=0;change<5;change++){
   t=layer(256,2,2);tap(t,600,500);clicks=GameActivity.clicks;
   if(change==0){GameActivity.kind=1;tap(t,200,800);GameActivity.kind=2;clean();clicks++;}
   if(change==1){t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,1000,500));t.onTouchEvent(two(2,0,500,500,1100,500));t.onTouchEvent(two(6,1,500,500,1100,500));t.onTouchEvent(one(1,500,500));}
   if(change==2)t.onTouchEvent(one(3,600,500));if(change==3){t.setBlocked(true);t.setBlocked(false);}if(change==4)t.onSizeChanged(2400,1080,2400,1080);
   t.placeObjectPreview();clean();assert !t.canUseObjectPreview()&&GameActivity.clicks==clicks;
  }
  // STARTED rotation disables Place and retains its original serial through an Activity handoff.
  t=layer(256,2,2);tap(t,600,500);GameActivity.rotateReply=(42L<<32)|1;GameActivity.rotateStatus=(42L<<32)|1;
  t.rotateObjectPreview();clicks=GameActivity.clicks;rotations=GameActivity.rotateCalls;t.placeObjectPreview();assert !t.canUseObjectPreview()&&GameActivity.clicks==clicks;
  TouchLayer replacement=new TouchLayer(new android.content.Context(),false);replacement.takePendingCommand(t);t.releaseAll();t.releaseLocal();
  GameActivity.rotateStatus=(42L<<32)|2;replacement.pollCommands();assert GameActivity.rotateCalls==rotations&&!replacement.canUseObjectPreview();noExtra(replacement);GameActivity.rotateReply=2;
  // Known no-effect receipts leave a valid preview available for an explicit retry.
  for(int status:new int[]{4,5,6}){
   t=layer(256,2,2);tap(t,600,500);GameActivity.rotateReply=status;t.rotateObjectPreview();assert t.canUseObjectPreview();
   GameActivity.rotateReply=(43L<<32)|1;GameActivity.rotateStatus=(43L<<32)|status;t.rotateObjectPreview();assert !t.canUseObjectPreview();
   t.pollCommands();assert t.canUseObjectPreview();noExtra(t);
  }
  GameActivity.rotateReply=2;
  // Kind6 exact eyedropper/design tools are click-only; drags/holds never begin world capture.
  t=layer(256,2,6);clicks=GameActivity.clicks;tap(t,600,500);clean();assert GameActivity.clicks==clicks+1&&!t.objectControlsVisible();
  t=layer(256,2,6);clicks=GameActivity.clicks;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,900,650));assert !GameActivity.mouse;t.onTouchEvent(one(1,900,650));clean();assert GameActivity.clicks==clicks;
  t=layer(256,2,6);t.onTouchEvent(one(0,600,500));Handler.advance(450);t.onTouchEvent(one(1,600,500));clean();assert GameActivity.clicks==clicks;
  t=layer(256,2,6);int wheel=GameActivity.wheel;t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));t.onTouchEvent(two(2,0,400,500,800,500));
  t.onTouchEvent(two(6,1,400,500,800,500));t.onTouchEvent(one(1,400,500));clean();assert GameActivity.cameraZoom>0&&GameActivity.clicks==clicks;
  // Real Activity methods render exactly three accessible controls, guarded even for stale callbacks.
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=256;GameActivity.tool=2;GameActivity.kind=2;GameActivity.generation++;
  a.createObjectControls(new FrameLayout(a));a.refreshObjectControls();assert a.objectControls.visibility==0&&a.objectControls.children.size()==5&&a.rotateLeftButton.visibility==8;
  assert !a.rotateButton.enabled&&!a.placeButton.enabled&&a.cancelButton.enabled;
  assert a.rotateButton.description.contains("Повернуть")&&a.placeButton.description.contains("Поставить")&&a.cancelButton.description.contains("Отмена");
  assert ((android.graphics.drawable.GradientDrawable)a.placeButton.background).color==android.graphics.Color.rgb(200,211,239);
  clicks=GameActivity.clicks;tap(a.touch,600,500);assert a.placeButton.enabled&&GameActivity.clicks==clicks;
  a.placeButton.performClick();a.placeButton.performClick();clean();assert GameActivity.clicks==clicks+1&&!a.placeButton.enabled;
  tap(a.touch,600,500);a.onPause();a.onResume();a.refreshObjectControls();assert !a.placeButton.enabled;
  for(int mode:new int[]{1,2,4,8,16,32,64,128,256|1,256|1024,512|16}){GameActivity.context=mode;a.refreshObjectControls();assert a.objectControls.visibility==8;}
  GameActivity town=new GameActivity();GameActivity.active=town;GameActivity.context=64;GameActivity.tool=7;GameActivity.kind=2;
  town.createObjectControls(new FrameLayout(town));town.refreshObjectControls();
  assert town.objectControls.visibility==0&&town.placeButton.visibility==0&&town.cancelButton.visibility==0&&town.rotateButton.enabled&&town.placeButton.enabled&&town.cancelButton.enabled&&town.placeButton.alpha==1f;
  clicks=GameActivity.clicks;int clears=GameActivity.catalogClears;GameActivity.events.clear();
  town.placeButton.performClick();assert !town.placeButton.enabled;town.placeButton.performClick();
  clean();town.refreshObjectControls();assert GameActivity.clicks==clicks+1&&town.placeButton.enabled&&GameActivity.catalogClears==clears;
  GameActivity.events.clear();town.cancelButton.performClick();
  assert GameActivity.events.contains("key:27:true")&&GameActivity.events.stream().noneMatch(s->s.equals("catalog-clear"))&&GameActivity.catalogClears==clears;
  Handler.advance(90);assert !GameActivity.keys[27];
  town.rotateButton.performClick();assert GameActivity.keys[0xBC];clean();
  GameActivity.active=a;GameActivity.tool=2;GameActivity.context=512|16;a.refreshObjectControls();assert a.objectControls.visibility==8;
  assert a.helpButton.description.equals(GameActivity.text(R.string.interface_settings));
  for(int mode:new int[]{2,2|64,2|128,2|256,2|512}){GameActivity.context=mode;a.refreshObjectControls();assert a.helpButton.visibility==0;}
  GamePreferences.targetHint=false;
  GameActivity.context=2;a.touch.syncContext(64);a.touch.syncContext(2);a.refreshObjectControls();
  assert a.targetRadiusPanel.visibility==8&&a.targetRadiusTextPanel.visibility==8&&!GamePreferences.targetHint;
  a.touch.syncContext(128);a.touch.syncContext(2);a.refreshObjectControls();
  assert a.targetRadiusPanel.visibility==0&&a.targetRadiusTextPanel.visibility==0;
  assert ((android.widget.TextView)a.targetRadiusTextPanel.children.get(0)).text.equals("Размер касания");
  assert a.targetRadiusHint.visibility==0&&GamePreferences.targetHint;
  a.refreshObjectControls();assert a.targetRadiusHint.visibility==0;
  android.widget.SeekBar radius=(android.widget.SeekBar)a.targetRadiusPanel.children.get(0);
  assert radius.rotation==-90&&radius.max==44&&radius.progress==12;
  radius.listener.onProgressChanged(radius,44,true);
  assert a.targetRadiusHint.visibility==8;
  assert GamePreferences.targetRadius()==48&&radius.description.contains("96");
  long oldSize=GameActivity.gameSize;GameActivity.gameSize=(540L<<32)|1200;
  android.graphics.Canvas preview=new android.graphics.Canvas();a.touch.onDraw(preview);
  assert preview.circles==2&&preview.circleR==96&&preview.circleX==1200&&preview.circleY==540;
  GameActivity.gameSize=oldSize;GameActivity.context=128;a.touch.syncContext(128);a.refreshObjectControls();
  assert a.targetRadiusPanel.visibility==8;
  preview=new android.graphics.Canvas();a.touch.onDraw(preview);assert preview.circles==0;
  TouchLayer selectedRadius=layer(128,2,1);tap(selectedRadius,600,500);clean();assert GameActivity.pickedRadius==48;
  GameActivity.context=2;a.touch.syncContext(2);a.refreshObjectControls();assert a.targetRadiusHint.visibility==8;
  GamePreferences.targetRadius(16);
  for(int mode:new int[]{0,1,4,8,16,32,64,128,256,512,2|1,2|16,2|1024}){GameActivity.context=mode;a.refreshObjectControls();assert a.helpButton.visibility==8;}
  GameActivity.context=2;a.refreshObjectControls();a.helpButton.performClick();assert a.settingsDialog!=null;
  a.refreshObjectControls();assert a.helpButton.visibility==8;a.settingsDialog.dismiss();a.refreshObjectControls();assert a.helpButton.visibility==0;
  a.textDialog=new android.app.AlertDialog();a.refreshObjectControls();assert a.helpButton.visibility==8;a.textDialog=null;
  a.started=false;a.refreshObjectControls();assert a.helpButton.visibility==8;a.started=true;
  GameActivity.context=256;tap(a.touch,600,500);a.settingsDialog=new android.app.AlertDialog();a.refreshObjectControls();assert a.objectControls.visibility==8;
  clicks=GameActivity.clicks;a.touch.setBlocked(true);a.placeButton.listener.click(null);a.rotateButton.listener.click(null);assert GameActivity.clicks==clicks;
  a.settingsDialog=null;a.onDestroy();GameActivity.active=null;
 }
 static void pieDismiss(){
  // Off-item taps in an open pie click the native point outside the menu (the original closes there).
  TouchLayer t=layer(128,1|16384,1);GameActivity.events.clear();GameActivity.pickX=.1f;GameActivity.pickY=.2f;int warps=GameActivity.warps;
  t.onTouchEvent(one(0,1900,400));assert GameActivity.warps==warps&&!GameActivity.events.contains("move:240:216"):"no hover over the menu";
  t.onTouchEvent(one(1,1900,400));Handler.advance(50);
  assert GameActivity.events.contains("button:true:240:216")&&!GameActivity.events.contains("key:27:true"):GameActivity.events;
  Handler.advance(200);noExtra(t);
  t=layer(128,1|16384,1);GameActivity.events.clear();t.onTouchEvent(one(0,1900,400));Handler.advance(600);t.onTouchEvent(one(1,1900,400));Handler.advance(200);
  assert GameActivity.events.contains("button:true:240:216")&&!GameActivity.events.contains("right:true"):"a slow off-item tap closes, never right-clicks: "+GameActivity.events;noExtra(t);
  t=layer(128,1|16384,1);GameActivity.events.clear();t.onTouchEvent(one(0,1900,400));t.onTouchEvent(one(2,1990,400));t.onTouchEvent(one(1,1990,400));Handler.advance(200);
  for(String e:GameActivity.events)assert e.equals("pick"):"a drag from off-item space sends nothing: "+GameActivity.events;noExtra(t);
  // A slow tap on a pie item still selects: no right press (it cancels the menu), left click on release.
  t=layer(1|128,1|32768,1);GameActivity.events.clear();GameActivity.pickX=.25f;GameActivity.pickY=.5f;
  t.onTouchEvent(one(0,600,540));Handler.advance(800);assert !GameActivity.events.contains("right:true"):GameActivity.events;
  t.onTouchEvent(one(1,600,540));Handler.advance(50);
  assert GameActivity.events.contains("button:true:600:540")&&!GameActivity.events.contains("right:true"):GameActivity.events;
  Handler.advance(200);noExtra(t);
  // A dragged finger on an item neither selects nor closes.
  t=layer(1|128,1|32768,1);GameActivity.events.clear();t.onTouchEvent(one(0,600,540));t.onTouchEvent(one(2,700,540));t.onTouchEvent(one(1,700,540));Handler.advance(200);
  for(String e:GameActivity.events)assert !e.startsWith("button")&&!e.startsWith("right")&&!e.startsWith("key"):GameActivity.events;noExtra(t);
  // A held original button stays pressed (left) and is released over it; a finger moved away releases off it.
  t=layer(128,1|65536,1);GameActivity.events.clear();GameActivity.pickX=.25f;GameActivity.pickY=.5f;
  t.onTouchEvent(one(0,640,560));Handler.advance(800);
  assert GameActivity.mouse&&GameActivity.events.contains("button:true:600:540")&&!GameActivity.events.contains("right:true"):GameActivity.events;
  t.onTouchEvent(one(1,640,560));assert !GameActivity.mouse&&GameActivity.events.contains("button:false:600:540"):GameActivity.events;
  Handler.advance(200);noExtra(t);
  t=layer(128,1|65536,1);GameActivity.events.clear();t.onTouchEvent(one(0,640,560));Handler.advance(800);
  t.onTouchEvent(one(2,1200,800));t.onTouchEvent(one(1,1200,800));
  assert !GameActivity.mouse&&GameActivity.events.contains("button:false:1200:800"):GameActivity.events;Handler.advance(200);noExtra(t);
  t=layer(128,1|65536|128,1);int cheats=GameActivity.cheatRequests;GameActivity.events.clear();t.onTouchEvent(one(0,640,560));Handler.advance(800);t.onTouchEvent(one(1,640,560));
  assert GameActivity.cheatRequests==cheats+1&&!GameActivity.events.contains("button:true:600:540"):"the ... button keeps its hold";Handler.advance(200);noExtra(t);
  GameActivity.pickX=.1f;GameActivity.pickY=.2f;
  // Outside a menu a hold is still the original right click.
  t=layer(128,1,1);GameActivity.events.clear();t.onTouchEvent(one(0,600,540));Handler.advance(800);t.onTouchEvent(one(1,600,540));Handler.advance(200);
  assert GameActivity.events.contains("right:true")&&!GameActivity.events.contains("button:true:600:540"):GameActivity.events;noExtra(t);
  GameActivity.pickX=.1f;GameActivity.pickY=.2f;
  // Back with an open pie clicks outside it too; without a pie it stays Escape.
  t=layer(1|128,1|16384,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("button:true:240:216")&&!GameActivity.events.contains("key:27:true"):GameActivity.events;noExtra(t);
  t=layer(128,1,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("key:27:true")&&!GameActivity.events.contains("button:true:240:216"):GameActivity.events;noExtra(t);
  // Back with the "..." drawer open: the button that closes it where the native side names one, else the mode's key.
  t=layer(2|128,1|131072,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("button:true:240:216")&&!GameActivity.events.contains("key:112:true")&&!GameActivity.events.contains("key:27:true"):GameActivity.events;noExtra(t);
  t=layer(2|64,1|131072,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("button:true:240:216")&&!GameActivity.events.contains("key:27:true"):GameActivity.events;noExtra(t);
  // A second Back while that click is still held adds nothing: no Escape, no second click.
  t=layer(2|64,1|131072,1);GameActivity.events.clear();t.back();t.back();Handler.advance(200);
  assert java.util.Collections.frequency(GameActivity.events,"button:true:240:216")==1&&!GameActivity.events.contains("key:27:true"):GameActivity.events;noExtra(t);
  t=layer(2|64,1,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("key:27:true")&&!GameActivity.events.contains("button:true:240:216"):GameActivity.events;noExtra(t);
  // The Legacy town does not report its drawer: Back asks there each time. No button named: Escape. A dialog: no question.
  // A game text field that has the focus behind the drawer changes nothing.
  for(int mode:new int[]{64,64|1,64|16,64|1024})for(boolean named:new boolean[]{true,false}){
   t=layer(mode,named?1|131072:1,1);GameActivity.events.clear();t.back();Handler.advance(200);boolean click=named&&(mode&~1024)==64;
   assert GameActivity.events.contains("pick")==((mode&~1024)==64)&&GameActivity.events.contains("button:true:240:216")==click&&GameActivity.events.contains("key:27:true")!=click:mode+" "+GameActivity.events;noExtra(t);
  }
  t=layer(64,1|4|131072,1);GameActivity.events.clear();t.back();Handler.advance(200); // a drag source under the corner is no exit
  assert GameActivity.events.contains("key:27:true")&&!GameActivity.events.contains("button:true:240:216"):GameActivity.events;noExtra(t);
  // The same in a Castaway lot; on its map (no button named) and under a dialog Back stays Escape.
  for(int mode:new int[]{128,256,512})for(boolean named:new boolean[]{true,false}){
   layer(2|mode,named?1|131072:1,1);t=new TouchLayer(new android.content.Context(),true);t.syncContext(2|mode);GameActivity.events.clear();t.back();Handler.advance(200);
   assert GameActivity.events.contains("button:true:240:216")==named&&GameActivity.events.contains("key:27:true")!=named:mode+" "+GameActivity.events;noExtra(t);
  }
  // Create-a-Sim in every edition: a household tab closes the drawer; no button named or a dialog: Escape.
  // The family's name has the focus when the screen opens (1024): the drawer over it still closes with the first Back.
  for(boolean cs:new boolean[]{false,true})for(int mode:new int[]{4,4|2,4|1,4|1024,4|2|1024,4|1|1024})for(boolean named:new boolean[]{true,false}){
   t=layer(mode,named?1|131072:1,1);if(cs){t=new TouchLayer(new android.content.Context(),true);t.syncContext(mode);}
   GameActivity.events.clear();t.back();Handler.advance(200);boolean click=named&&(mode&~(2|1024))==4;
   assert GameActivity.events.contains("button:true:240:216")==click&&(!click||!GameActivity.events.contains("key:27:true"))&&(click||mode==(4|2)&&!cs||GameActivity.events.contains("key:27:true")):cs+" "+mode+" "+named+" "+GameActivity.events;noExtra(t);
  }
  // Legacy: Options over the rewards panel (a Buy context) belongs to Live, also after the layer is made anew; over Buy it stays Buy.
  for(boolean shown:new boolean[]{true,false})for(boolean anew:new boolean[]{true,false}){
   GameActivity.rewards=shown;t=layer(256,1,0);t.syncContext(256);GameActivity.rewards=false;GameActivity.context=2;t.syncContext(2);t.syncContext(2);
   if(anew){TouchLayer next=layer(2,1,0);next.takePendingCommand(t);t=next;}
   GameActivity.events.clear();t.back();
   assert GameActivity.events.get(0).equals("key:"+(shown?0x70:0x71)+":true"):shown+" "+anew+" "+GameActivity.events;noExtra(t);
  }
  // The rewards panel of the Stories: its Live button; in Buy without that panel, and with no button named, Back stays Escape.
  for(boolean shown:new boolean[]{true,false})for(boolean named:new boolean[]{true,false}){
   layer(256,named?1|131072:1,1);t=new TouchLayer(new android.content.Context(),true);t.syncContext(256);GameActivity.rewards=shown;GameActivity.events.clear();t.back();Handler.advance(200);GameActivity.rewards=false;
   assert GameActivity.events.contains("button:true:240:216")==(shown&&named)&&GameActivity.events.contains("key:27:true")!=(shown&&named):shown+" "+named+" "+GameActivity.events;noExtra(t);
  }
  layer(1|2|128,1|131072,1);t=new TouchLayer(new android.content.Context(),true);t.syncContext(1|2|128);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("key:27:true")&&!GameActivity.events.contains("button:true:240:216"):GameActivity.events;noExtra(t);
  t=layer(2|128,1|16384,1);GameActivity.events.clear();t.back();Handler.advance(200);
  assert GameActivity.events.contains("key:112:true")&&!GameActivity.events.contains("button:true:240:216"):GameActivity.events;noExtra(t);
  GameActivity.pickX=GameActivity.pickY=-1;
 }
 static void radialMenu(){
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=256;GameActivity.tool=1;
  a.createObjectControls(a.root);a.refreshObjectControls();a.showToolMenu();assert a.toolsButton.visibility==8&&a.toolMenu==null;
  GamePreferences.showGameTools(true);a.refreshObjectControls();assert a.toolsButton.visibility==0;
  int clicks=GameActivity.clicks,requests=GameActivity.toolMenuRequests;
  GameActivity.context=512;GameActivity.buildTool=1;GameActivity.buildIdentity++;a.refreshObjectControls();
  a.buildButtons.remove.performClick();a.buildButtons.area.performClick();assert GameActivity.keys[0x11]&&GameActivity.keys[0x10];
  a.toolsButton.performClick();assert a.toolMenu!=null&&a.toolMenu.children.size()==10;
  assert !GameActivity.keys[0x11]&&!GameActivity.keys[0x10]&&!BuildButtons.latched():"radial tool menu must release both keys immediately";
  assert a.inputOverlayOpen()&&a.buildButtons.visibility==8;
  assert a.objectControls.visibility==8&&a.toolsButton.visibility==8;
  for(int i=0;i<9;++i)assert ((Button)a.toolMenu.children.get(i)).icon!=0;
  ((Button)a.toolMenu.children.get(3)).performClick();assert a.toolMenu==null&&GameActivity.toolMenuRequests==requests+1&&GameActivity.lastToolMenuAction==3;
  assert GameActivity.clicks==clicks;
  a.toolsButton.longListener.click(null);assert a.toolMenu!=null;a.onBackPressed();assert a.toolMenu==null&&GameActivity.toolMenuRequests==requests+1;
  a.showToolMenu();FrameLayout stale=a.toolMenu;GameActivity.layoutEpoch++;
  ((Button)stale.children.get(0)).performClick();assert a.toolMenu==null&&GameActivity.toolMenuRequests==requests+1;
  GameActivity.context=128;a.showToolMenu();assert a.toolMenu==null;a.refreshObjectControls();assert a.toolsButton.visibility==8;
  GameActivity.photo=true;a.refreshObjectControls();assert a.photoControls.visibility==0;
  GameActivity.context|=1;a.refreshObjectControls();assert a.photoControls.visibility==8;GameActivity.photo=false;
  a.onDestroy();GameActivity.active=null;clean();
 }
 static void objectRotation(){
  TouchLayer t=layer(256,2,2);int calls=GameActivity.rotateCalls,clicks=GameActivity.clicks;
  t.onTouchEvent(one(0,600,500));Handler.advance(450);
  assert t.canUseObjectPreview()&&GameActivity.rotateCalls==calls;
  t.onTouchEvent(one(2,650,520));assert t.canUseObjectPreview()&&GameActivity.rotateCalls==calls;
  t.onTouchEvent(one(1,650,520));assert t.canUseObjectPreview()&&GameActivity.clicks==clicks;
  t.placeObjectPreview();clean();assert GameActivity.clicks==clicks+1;
  for(int direction:new int[]{-1,1}){
   t=layer(256,2,2);calls=GameActivity.rotateCalls;int camera=GameActivity.cameraCommands;
   t.onTouchEvent(one(0,600,500));Handler.advance(450);
   t.onTouchEvent(two(5,1,600,500,1000,500));
   t.onTouchEvent(two(2,0,600,500,700,500+direction*350));
   assert GameActivity.rotateCalls==calls+1&&GameActivity.lastDirection==direction;
   assert GameActivity.cameraCommands==camera;
   t.onTouchEvent(two(6,1,600,500,700,500+direction*350));t.onTouchEvent(one(1,600,500));
   assert t.canUseObjectPreview();noExtra(t);
  }
  t=layer(256,2,2);calls=GameActivity.rotateCalls;t.onTouchEvent(one(0,600,500));Handler.advance(450);
  GameActivity.layoutEpoch++;t.onTouchEvent(two(5,1,600,500,1000,500));
  t.onTouchEvent(two(2,0,600,500,700,850));assert GameActivity.rotateCalls==calls;noExtra(t);
  GameActivity.layoutEpoch=0;
 }
 static void catalogSelectionHandoff(){
  for(int phase=0;phase<3;phase++){
   layer(512,65,1);TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(512);
   tap(t,1800,850);Handler.advance(140);assert !GameActivity.mouse;
   GameActivity.kind=2;GameActivity.generation++;int points=GameActivity.csClicks; // UI capture can renew the same Hand nonce
   t.onTouchEvent(one(0,600,500));
   if(phase==0){GameActivity.tool=3;GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());}
   t.onTouchEvent(one(1,600,500));Handler.advance(50);
   if(phase!=0){
    assert GameActivity.csClicks==points:"catalog still pending must not pick with the Hand";
    if(phase==2)Handler.advance(220); // original UI update was a long frame
    GameActivity.tool=3;GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());
   }
   Handler.advance(32);assert GameActivity.csClicks==points+1:"first floor tap survived phase "+phase;
   Handler.advance(1000);assert GameActivity.csClicks==points+1;noExtra(t);
  }
  for(int reject=0;reject<8;reject++){
   layer(512,65,1);TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(512);
   tap(t,1800,850);Handler.advance(140);GameActivity.kind=2;int points=GameActivity.csClicks;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(1,600,500));Handler.advance(50);
   if(reject==0){GameInput.nativeKey(27,true);GameInput.nativeKey(27,false);}
   if(reject==1)GameActivity.layoutEpoch++;
   if(reject==2)GameActivity.context=16;
   if(reject==3)GameActivity.gameSize++;
   if(reject==4)t.releaseAll();
   if(reject==5)t.setBlocked(true);
   if(reject!=6){GameActivity.tool=reject==7?2:3;GameActivity.generation++;}
   Handler.advance(1200);assert GameActivity.csClicks==points:"catalog receipt rejection "+reject;
   noExtra(t);GameActivity.context=512;GameActivity.layoutEpoch=0;GameActivity.gameSize=(1080L<<32)|2400;
  }
  // An unrelated world tool change has no catalog receipt and remains rejected.
  layer(512,2,1);TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(512);
  int points=GameActivity.csClicks;tap(t,600,500);GameActivity.tool=3;GameActivity.generation++;
  t.syncToolToken(GameActivity.nativeTouchToolToken());clean();assert GameActivity.csClicks==points;noExtra(t);
 }
 static void catalogDrag(){
  TouchLayer t=layer(256,105,1);int clicks=GameActivity.clicks,scrolls=GameActivity.scrolls;
  GameActivity.hitAt=(x,y)->y<.5f?2:105;
  t.onTouchEvent(one(0,1800,800));
  t.onTouchEvent(one(2,1750,760));assert GameActivity.clicks==clicks+1&&GameActivity.scrolls==scrolls&&!GameActivity.mouse;
  GameActivity.tool=2;GameActivity.generation++;t.onTouchEvent(one(2,1600,700));
  assert GameActivity.clicks==clicks+1&&GameActivity.scrolls==scrolls;
  t.onTouchEvent(one(2,1300,450));t.onTouchEvent(one(1,1300,450));clean();
  assert GameActivity.clicks==clicks+1&&t.canUseObjectPreview();noExtra(t);
  t=layer(256,105,1);clicks=GameActivity.clicks;scrolls=GameActivity.scrolls;
  t.onTouchEvent(one(0,1800,800));t.onTouchEvent(one(2,1500,800));t.onTouchEvent(one(1,1500,800));clean();
  assert GameActivity.clicks==clicks&&GameActivity.scrolls>scrolls;noExtra(t);
 }
 static TouchLayer fillLayer(int kind){TouchLayer t=layer(512,2,3);GameActivity.fillKind=kind;return t;}
 static void areaFill(){
  GameActivity.gameSize=(1080L<<32)|2400;GameActivity.layoutEpoch=0;GameActivity.fillReply=2;
  for(int kind:new int[]{1,2}){
   TouchLayer t=fillLayer(kind);int calls=GameActivity.fillCalls,clicks=GameActivity.clicks,effects=GameActivity.fillEffects;
   GameActivity.events.clear();t.onTouchEvent(one(0,600,500));Handler.advance(449);assert GameActivity.fillCalls==calls;
   Handler.advance(1);assert GameActivity.fillCalls==calls&&GameActivity.clicks==clicks;
   assert GameActivity.lastNotice.contains("подготовлено")&&GameActivity.lastNotice.contains("Отпустите");
   Handler.advance(1200);assert GameActivity.fillCalls==calls; // Holding never mutates the native tool.
   t.onTouchEvent(one(2,650,550));t.onTouchEvent(one(1,650,550));assert GameActivity.fillCalls==calls+1&&GameActivity.fillEffects==effects+1;
   assert GameActivity.fillToken==GameActivity.nativeTouchToolToken()&&GameActivity.fillContext==512;
   assert GameActivity.fillSize==GameActivity.gameSize&&GameActivity.fillEpoch==0;
   assert Math.round(GameActivity.fillX*2400)==600&&Math.round(GameActivity.fillY*1080)==500;
   t.onTouchEvent(one(1,650,550));clean();assert GameActivity.fillCalls==calls+1&&GameActivity.clicks==clicks;
   assert GameActivity.events.stream().noneMatch(s->s.startsWith("button:")||s.startsWith("key:"));
  }
  for(String edition:new String[]{"castaway","petstories","lifestories"}){
   GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation++;GameActivity.fillKind=1;
   TouchLayer shared=new TouchLayer(new android.content.Context(),true);shared.syncContext(512);
   int prior=GameActivity.fillCalls;shared.onTouchEvent(one(0,600,500));Handler.advance(450);assert GameActivity.fillCalls==prior:edition;
   shared.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==prior+1:edition;
  }
  // Busy picker: replay a finished hold, a still-held finger, and movement
  // on either side of the original deadline. Each trial ends with a fill.
  for(int kind:new int[]{1,2})for(int trial=0;trial<5;trial++){
   TouchLayer shared=edition(true,512,2,3);GameActivity.fillKind=kind;
   int prior=GameActivity.fillCalls,points=GameActivity.csClicks;
   tap(shared,600,500);Handler.advance(80);assert GameActivity.csClicks==points+1;
   GameActivity.drawingBusy=true;
   if(trial>=3){
    shared.onTouchEvent(one(0,630,510));Handler.advance(449);
    if(trial==3)shared.onTouchEvent(one(2,730,510));
    else shared.onTouchEvent(two(5,1,630,510,900,520));
    Handler.advance(151);
    if(trial==4)shared.onTouchEvent(two(6,1,630,510,900,520));
    shared.onTouchEvent(one(1,630,510));
    GameActivity.drawingBusy=false;Handler.advance(200);
    assert GameActivity.fillCalls==prior&&!GameActivity.mouse;
    GameActivity.drawingBusy=true;
   }
   shared.onTouchEvent(one(0,630,510));
   if(trial==1){
    Handler.advance(300);GameActivity.drawingBusy=false;GameActivity.lastNotice="";
    Handler.advance(149);assert !GameActivity.lastNotice.contains("подготовлено");
    Handler.advance(1);assert GameActivity.lastNotice.contains("подготовлено");
    shared.onTouchEvent(one(1,630,510));
   }else{
    Handler.advance(450);
    if(trial==2)shared.onTouchEvent(one(2,730,510));
    Handler.advance(150);shared.onTouchEvent(one(1,630,510));
    Handler.advance(900);assert GameActivity.fillCalls==prior;GameActivity.drawingBusy=false;
   }
   clean();assert GameActivity.fillCalls==prior+1&&GameActivity.csClicks==points+1:"deferred fill "+trial;
   assert Math.round(GameActivity.fillX*2400)==630&&Math.round(GameActivity.fillY*1080)==510;
   shared.releaseAll();clean();
  }
  // A drag before the hold threshold retains the native stroke, rather than area fill.
  TouchLayer t=fillLayer(1);int calls=GameActivity.fillCalls,clicks=GameActivity.clicks;
  t.onTouchEvent(one(0,600,500));Handler.advance(449);t.onTouchEvent(one(2,650,550));Handler.advance(500);assert GameActivity.mouse;
  t.onTouchEvent(one(1,700,575));clean();assert GameActivity.fillCalls==calls&&GameActivity.clicks==clicks+1;
  t=fillLayer(1);tap(t,600,500);clean();assert GameActivity.fillCalls==calls&&GameActivity.clicks==clicks+2;
  // Both pointer release orders cancel locally; the remaining finger cannot fill, pan or place.
  for(int lift:new int[]{0,1}){
   t=fillLayer(2);t.onTouchEvent(one(0,600,500));Handler.advance(450);GameActivity.events.clear();clicks=GameActivity.clicks;
   t.onTouchEvent(two(5,1,600,500,1000,700));t.onTouchEvent(two(2,0,700,600,1100,800));
   t.onTouchEvent(two(6,lift,700,600,1100,800));int remaining=lift==0?19:7;
   t.onTouchEvent(event(2,0,new int[]{remaining},new float[]{1200},new float[]{900}));t.onTouchEvent(event(1,0,new int[]{remaining},new float[]{1200},new float[]{900}));
   clean();assert GameActivity.fillCalls==calls&&GameActivity.clicks==clicks&&GameActivity.events.isEmpty();
  }
  // Only exact Floor/Wallpaper in Build may arm, even if an advisory kind is stale.
  for(int[] setup:new int[][]{{512,2,3,0},{512,2,3,3},{256,2,3,1},{4,2,0,1},{512,1,3,1},{512,0,3,1},{512,2,2,1}}){
   t=layer(setup[0],setup[1],setup[2]);GameActivity.fillKind=setup[3];t.onTouchEvent(one(0,600,500));Handler.advance(450);t.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==calls;
  }
  // Cancellation before release is local: Back, CANCEL, blocking, lifecycle and size callbacks.
  for(int cancel=0;cancel<7;cancel++){
   t=fillLayer(1);t.onTouchEvent(one(0,600,500));Handler.advance(450);GameActivity.events.clear();
   if(cancel==0)t.back();if(cancel==1)t.onTouchEvent(one(3,600,500));if(cancel==2)t.setBlocked(true);
   if(cancel==3)t.releaseAll();if(cancel==4)t.onSizeChanged(2300,1080,2400,1080);if(cancel==5)t.onDetachedFromWindow();if(cancel==6)t.releaseLocal();
   t.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==calls&&GameActivity.events.isEmpty();
  }
  // Capture snapshots after the owner fence. Reject every changed identity at release, even without a poll/callback.
  t=fillLayer(1);GameActivity.onPick=()->{GameActivity.generation++;GameActivity.gameSize=(600L<<32)|800;GameActivity.layoutEpoch=17;};
  t.onTouchEvent(one(0,600,500));Handler.advance(450);t.onTouchEvent(one(1,600,500));assert GameActivity.fillCalls==++calls;
  assert GameActivity.fillToken==GameActivity.nativeTouchToolToken()&&GameActivity.fillSize==GameActivity.gameSize&&GameActivity.fillEpoch==17;noExtra(t);
  for(int changed=0;changed<7;changed++){
   t=fillLayer(1);t.onTouchEvent(one(0,600,500));Handler.advance(450);GameActivity.events.clear();
   if(changed==0)GameActivity.generation++;if(changed==1)GameActivity.context|=1024;if(changed==2)GameActivity.gameSize++;if(changed==3)GameActivity.layoutEpoch++;
   if(changed==4)android.view.View.width--;if(changed==5)android.view.View.height--;if(changed==6)GameActivity.context=256;
   t.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==calls&&GameActivity.events.isEmpty();android.view.View.width=2400;android.view.View.height=1080;
  }
  // The regular context/tool poll and layout-epoch poll discard local preparation too.
  for(int changed=0;changed<3;changed++){
   t=fillLayer(2);t.onTouchEvent(one(0,600,500));Handler.advance(450);GameActivity.events.clear();
   if(changed==0){GameActivity.context|=1024;t.syncContext(GameActivity.context);}
   if(changed==1){GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());}
   if(changed==2){GameActivity.layoutEpoch++;t.pollCommands();}
   t.onTouchEvent(two(5,1,600,500,1000,700));t.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==calls&&GameActivity.events.isEmpty();
  }
  // A native STARTED result retains one serial, blocks new input, and polls only Fill status.
  t=fillLayer(1);GameActivity.fillReply=(43L<<32)|1;GameActivity.fillStatus=(43L<<32)|1;
  t.onTouchEvent(one(0,600,500));Handler.advance(450);t.onTouchEvent(one(1,600,500));assert GameActivity.fillCalls==++calls;
  int polls=GameActivity.fillPolls,rotatePolls=GameActivity.rotatePolls;t.pollCommands();t.pollCommands();
  assert GameActivity.fillCalls==calls&&GameActivity.fillPolls==polls+2&&GameActivity.fillPollSerial==43&&GameActivity.rotatePolls==rotatePolls;
  GameActivity.events.clear();t.back();tap(t,1000,500);t.releaseAll();t.setBlocked(true);t.setBlocked(false);assert GameActivity.events.isEmpty();
  GameActivity.fillStatus=(42L<<32)|2;t.pollCommands();tap(t,1000,500);assert GameActivity.events.isEmpty();
  GameActivity.fillStatus=43L<<32;t.pollCommands();assert GameActivity.lastNotice.contains("не подтверждён")&&!GameActivity.lastNotice.contains("отменено");
  t.onTouchEvent(two(5,1,600,500,1000,700));t.onTouchEvent(one(1,600,500));clean();assert GameActivity.fillCalls==calls&&GameActivity.events.isEmpty();
  // Actual owner pause/resume cannot reissue STARTED work or commit an armed pre-pause gesture.
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.fillKind=1;GameActivity.generation++;
  a.touch.onTouchEvent(one(0,600,500));Handler.advance(450);a.onPause();a.onResume();a.touch.onTouchEvent(one(1,600,500));assert GameActivity.fillCalls==calls;
  a.touch.onTouchEvent(one(0,600,500));Handler.advance(450);a.touch.onTouchEvent(one(1,600,500));assert GameActivity.fillCalls==++calls;
  a.onPause();a.onResume();GameActivity.fillStatus=(43L<<32)|5;a.touch.pollCommands();assert GameActivity.fillCalls==calls&&GameActivity.fillPollSerial==43;
  assert GameActivity.lastNotice.contains("до выполнения");a.onDestroy();GameActivity.active=null;
  GameActivity.fillReply=2;GameActivity.fillKind=0;GameActivity.gameSize=(1080L<<32)|2400;GameActivity.layoutEpoch=0;
 }
 static void commandHandoff(){
  for(int kind:new int[]{1,2}){
   GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=kind==1?256:512;GameActivity.kind=2;
   GameActivity.tool=kind==1?2:3;GameActivity.fillKind=kind==1?0:1;GameActivity.selectedObject=true;GameActivity.generation++;
   GameActivity.rotateReply=(42L<<32)|1;GameActivity.rotateStatus=(42L<<32)|1;
   GameActivity.fillReply=(43L<<32)|1;GameActivity.fillStatus=(43L<<32)|1;
   int calls=kind==1?GameActivity.rotateCalls:GameActivity.fillCalls;
   a.touch.onTouchEvent(one(0,600,500));Handler.advance(450);a.touch.onTouchEvent(one(1,600,500));if(kind==1)a.touch.rotateObjectPreview();
   assert (kind==1?GameActivity.rotateCalls:GameActivity.fillCalls)==calls+1;
   GameActivity b=new GameActivity();b.claim();GameActivity.active=b;b.touch.setBlocked(false);GameActivity.events.clear();
   int polls=kind==1?GameActivity.rotatePolls:GameActivity.fillPolls;
   a.touch.pollCommands();a.onPause();a.onWindowFocusChanged(false);a.touch.onTouchEvent(one(3,600,500));
   assert (kind==1?GameActivity.rotatePolls:GameActivity.fillPolls)==polls;
   b.onBackPressed();tap(b.touch,1000,500);assert GameActivity.events.isEmpty();
   b.touch.pollCommands();assert (kind==1?GameActivity.rotatePollSerial:GameActivity.fillPollSerial)==(kind==1?42:43);
   assert (kind==1?GameActivity.rotateCalls:GameActivity.fillCalls)==calls+1;
   GameActivity.rotateStatus=(42L<<32)|2;GameActivity.fillStatus=(43L<<32)|2;b.touch.pollCommands();
   b.onBackPressed();assert GameActivity.events.contains("key:"+72+":true");clean();b.onDestroy();GameActivity.active=null;
  }
  GameActivity.rotateReply=GameActivity.fillReply=2;GameActivity.fillKind=0;
 }
 static void multi(){
  for(int mode:new int[]{64,128,256,512})for(int lift:new int[]{0,1}){
   TouchLayer resumed=layer(mode,2,1);GameActivity.events.clear();int clicks=GameActivity.clicks;
   resumed.onTouchEvent(one(0,500,500));resumed.onTouchEvent(two(5,1,500,500,800,500));
   resumed.onTouchEvent(two(2,0,500,470,800,530));resumed.onTouchEvent(two(6,lift,500,470,800,530));
   int remaining=lift==0?19:7,commands=GameActivity.cameraCommands;
   resumed.onTouchEvent(event(2,0,new int[]{remaining},new float[]{900},new float[]{600}));
   assert GameActivity.cameraCommands==commands+1;
   resumed.onTouchEvent(event(5,1,new int[]{remaining,55},new float[]{900,1200},new float[]{600,600}));
   resumed.onTouchEvent(event(2,0,new int[]{remaining,55},new float[]{880,1220},new float[]{580,620}));
   assert GameActivity.cameraCommands==commands+2;
   resumed.onTouchEvent(event(6,1,new int[]{remaining,55},new float[]{880,1220},new float[]{580,620}));
   resumed.onTouchEvent(event(1,0,new int[]{remaining},new float[]{880},new float[]{580}));clean();
   assert GameActivity.clicks==clicks&&GameActivity.events.stream().noneMatch(s->s.startsWith("button:"));
  }
  for(int lift:new int[]{0,1}){
   TouchLayer t=layer(4|1024,2,0);int wheel=GameActivity.wheel;t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));t.onTouchEvent(two(2,0,400,500,800,500));assert GameActivity.wheel>wheel&&!GameActivity.mouse;
   t.onTouchEvent(two(6,lift,400,500,800,500));wheel=GameActivity.wheel;int remaining=lift==0?19:7;t.onTouchEvent(event(2,0,new int[]{remaining},new float[]{1200},new float[]{700}));t.onTouchEvent(event(1,0,new int[]{remaining},new float[]{1200},new float[]{700}));assert GameActivity.wheel==wheel;clean();
  }
  TouchLayer buildCamera=layer(512,2,3);int beforeClicks=GameActivity.clicks,beforeWheel=GameActivity.wheel;buildCamera.onTouchEvent(one(0,500,500));buildCamera.onTouchEvent(two(5,1,500,500,700,500));buildCamera.onTouchEvent(two(2,0,400,500,800,500));assert GameActivity.cameraZoom>0&&GameActivity.clicks==beforeClicks;noExtra(buildCamera);
  TouchLayer t=layer(4,1,0);int pans=GameActivity.casPans,clicks=GameActivity.clicks;t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));t.onTouchEvent(two(2,0,500,600,700,600));assert GameActivity.casPans==pans+1&&GameActivity.clicks==clicks;noExtra(t);
  t=layer(128,2,1);t.onTouchEvent(one(0,400,400));t.onTouchEvent(two(5,1,400,400,700,400));GameActivity.kind=1;t.onTouchEvent(three(5,2));t.onTouchEvent(three(2,0));int wheel=GameActivity.wheel;t.onTouchEvent(three(6,0));t.onTouchEvent(event(2,0,new int[]{19,31},new float[]{300,1500},new float[]{400,400}));assert GameActivity.wheel==wheel;noExtra(t);
 }
 static void contextHold(){
  for(int cancel=0;cancel<3;cancel++){
   TouchLayer t=layer(128,1,1);GameActivity.events.clear();int clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,900,700));Handler.advance(450);assert GameActivity.rightMouse;
   if(cancel==0)t.onTouchEvent(one(1,900,700));else if(cancel==1)t.releaseAll();else t.back();
   clean();assert GameActivity.clicks==clicks;
   assert GameActivity.events.contains("right:true")&&GameActivity.events.contains("right:false");
   assert GameActivity.events.stream().noneMatch(s->s.startsWith("button:"));
  }
  for(int kind:new int[]{5,17}){
   TouchLayer t=layer(128,kind,1);GameActivity.events.clear();t.onTouchEvent(one(0,900,700));Handler.advance(450);
   assert !GameActivity.rightMouse;t.onTouchEvent(one(1,900,700));noExtra(t);
  }
 }
 static void widgetSwipes(){
  for(int kind:new int[]{41,105}){
   TouchLayer t=layer(64,kind,0);int scrolls=GameActivity.scrolls,clicks=GameActivity.clicks,amount=GameActivity.scrollAmount;
   t.onTouchEvent(one(0,900,800));t.onTouchEvent(one(2,836,800));t.onTouchEvent(one(1,836,800));clean();
   assert GameActivity.scrolls==scrolls+1&&GameActivity.scrollAmount==amount-1&&GameActivity.clicks==clicks&&!GameActivity.mouse;
  }

  for(int flag:new int[]{256,512}){
   TouchLayer t=layer(128,1|flag,1);int clicks=GameActivity.clicks,scrolls=GameActivity.scrolls,amount=GameActivity.scrollAmount;
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,flag==256?564:500,flag==512?540:500));
   assert GameActivity.scrolls==scrolls+1&&GameActivity.scrollAmount==amount+1&&!GameActivity.mouse;
   t.onTouchEvent(one(2,flag==256?436:500,flag==512?460:500));
   assert GameActivity.scrollAmount==amount-1;t.onTouchEvent(one(1,500,500));clean();assert GameActivity.clicks==clicks;
   t=layer(128,1|flag,1);tap(t,500,500);clean();assert GameActivity.clicks==clicks+1;
   GamePreferences.swipes=false;t=layer(128,1|flag,1);scrolls=GameActivity.scrolls;
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,600,600));assert !GameActivity.mouse&&GameActivity.scrolls==scrolls;noExtra(t);GamePreferences.swipes=true;
   t=layer(128,1|flag,1);scrolls=GameActivity.scrolls;t.onTouchEvent(one(0,500,500));GameActivity.layoutEpoch++;
   t.onTouchEvent(one(2,600,600));assert GameActivity.scrolls==scrolls;noExtra(t);
   t=layer(128,1|flag,1);scrolls=GameActivity.scrolls;
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(one(2,flag==256?505:500,flag==512?505:500));
   t.onTouchEvent(one(2,flag==256?531:500,flag==512?519:500));assert GameActivity.scrolls==scrolls;
   t.onTouchEvent(one(2,flag==256?532:500,flag==512?520:500));assert GameActivity.scrolls==scrolls+1;
   // Keep the original widget as owner when the finger leaves its bounds.
   GameActivity.kind=2;t.onTouchEvent(one(2,flag==256?900:500,flag==512?900:500));assert GameActivity.scrolls>scrolls+1&&!GameActivity.mouse;
   noExtra(t);
  }
  TouchLayer t=layer(64,129,0);int cheats=GameActivity.cheatRequests,clicks=GameActivity.clicks,notices=GameActivity.notices;
  t.onTouchEvent(one(0,500,500));Handler.advance(450);assert GameActivity.cheatRequests==cheats+1;
  t.onTouchEvent(one(1,500,500));clean();assert GameActivity.clicks==clicks&&GameActivity.notices==notices;
  t=layer(64,129,0);tap(t,500,500);clean();assert GameActivity.clicks==clicks+1&&GameActivity.notices==notices+1;
  assert GameActivity.lastNotice.equals(GameActivity.text(R.string.cheat_menu_hint));
  tap(t,500,500);clean();assert GameActivity.clicks==clicks+2&&GameActivity.notices==notices+1;
 }
 static void cancelTap(){
  for(int mode:new int[]{64,128,256,512}){
   TouchLayer tilt=layer(mode,2,1);GameActivity.cameraPitch=GameActivity.cameraTurn=GameActivity.cameraDx=GameActivity.cameraDy=0;
   tilt.onTouchEvent(one(0,500,500));tilt.onTouchEvent(two(5,1,500,500,900,500));
   tilt.onTouchEvent(two(2,0,500,680,900,680));
   assert Math.abs(GameActivity.cameraPitch-(float)Math.PI/6)<.0001f;
   assert GameActivity.cameraTurn==0&&GameActivity.cameraDx==0&&GameActivity.cameraDy==0;
   noExtra(tilt);
  }
  TouchLayer town=layer(64,2,0);GameActivity.cameraDx=GameActivity.cameraDy=0;int commands=GameActivity.cameraCommands;GameActivity.events.clear();
  town.onTouchEvent(one(0,500,500));town.onTouchEvent(one(2,740,608));
  assert GameActivity.cameraCommands==commands+1&&Math.abs(GameActivity.cameraDx-.1f)<.0001f&&Math.abs(GameActivity.cameraDy-.1f)<.0001f;
  for(int[] origin:new int[][]{{600,300},{1400,600}}){
   town=layer(64,2,0);GameActivity.cameraDx=GameActivity.cameraDy=0;
   int x=origin[0],y=origin[1];
   town.onTouchEvent(one(0,x,y));town.onTouchEvent(one(2,x+200,y+90));town.onTouchEvent(one(1,x+240,y+108));clean();
   assert Math.abs(GameActivity.cameraDx-.1f)<.0001f&&Math.abs(GameActivity.cameraDy-.1f)<.0001f;
  }
  town.onTouchEvent(one(1,740,608));clean();assert GameActivity.events.stream().noneMatch(s->s.startsWith("key:"));
  for(int kind:new int[]{1,8193}){
   TouchLayer live=layer(128,kind,0);GameActivity.cameraDx=GameActivity.cameraDy=0;int clicks=GameActivity.clicks;
   live.onTouchEvent(one(0,1000,500));live.onTouchEvent(one(2,1200,590));live.onTouchEvent(one(1,1240,608));clean();
   float expected=kind==8193?.1f:0;
   assert Math.abs(GameActivity.cameraDx-expected)<.0001f&&Math.abs(GameActivity.cameraDy-expected)<.0001f;
   assert GameActivity.clicks==clicks;
   live.onTouchEvent(one(0,1000,500));live.onTouchEvent(one(1,1000,500));clean();
   assert GameActivity.clicks==clicks+1;
  }
  town=layer(64,2,0);GameActivity.cameraPitch=GameActivity.cameraTurn=0;commands=GameActivity.cameraCommands;
  town.onTouchEvent(one(0,500,500));town.onTouchEvent(two(5,1,500,500,700,500));
  town.onTouchEvent(two(2,0,500,480,700,520));assert GameActivity.cameraCommands==commands+1&&Math.abs(GameActivity.cameraTurn-(float)Math.atan2(40,200))<.0001f&&GameActivity.cameraPitch==0;noExtra(town);
  town=layer(64,2,0);GameActivity.cameraPitch=0;town.onTouchEvent(one(0,500,500));town.onTouchEvent(two(5,1,500,500,700,500));town.onTouchEvent(two(2,0,500,500,700,540));assert GameActivity.cameraPitch==0;noExtra(town);
  for(int mode:new int[]{256,512})for(int tool:new int[]{2,3,4,5,6})for(int lift:new int[]{0,1}){
   TouchLayer t=layer(mode,2,tool);GameActivity.events.clear();int clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,500,500));Handler.block(60);t.onTouchEvent(two(5,1,500,500,700,500));
   Handler.block(40);t.onTouchEvent(two(6,lift,500,500,700,500));
   t.onTouchEvent(event(1,0,new int[]{lift==0?19:7},new float[]{lift==0?700:500},new float[]{500}));
   assert GameActivity.events.contains("key:"+72+":true")&&GameActivity.clicks==clicks;clean();
  }
  // Reuse the actual view: the previous swipe/hold flags must not poison the next chord.
  for(int previous=0;previous<3;previous++){
   TouchLayer t=layer(256,previous==2?1:2,previous==2?1:2);
   t.onTouchEvent(one(0,500,500));
   if(previous==0)t.onTouchEvent(one(2,560,500));
   if(previous==1)Handler.advance(450);
   t.onTouchEvent(one(1,560,500));
   if(previous==2){GameActivity.kind=2;GameActivity.tool=2;GameActivity.generation++;}
   GameActivity.events.clear();
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,800,500));
   t.onTouchEvent(two(6,1,600,500,800,500));assert GameActivity.events.contains("key:72:true");
   t.onTouchEvent(one(1,600,500));clean();
  }
  for(int gap:new int[]{0,120,180,220})for(int lift:new int[]{0,1}){
   TouchLayer t=layer(256,2,2);GameActivity.events.clear();int clicks=GameActivity.clicks,clears=GameActivity.catalogClears;
   t.onTouchEvent(one(0,500,500));Handler.block(gap);t.onTouchEvent(two(5,1,500,500,700,500));
   Handler.block(40);t.onTouchEvent(two(2,0,510,504,690,496));t.onTouchEvent(two(6,lift,510,504,690,496));
   assert GameActivity.events.contains("key:72:true")&&GameActivity.catalogClears==clears+1;
   assert GameActivity.events.indexOf("key:72:true")<GameActivity.events.indexOf("catalog-clear");Handler.block(500);
   t.onTouchEvent(event(1,0,new int[]{lift==0?19:7},new float[]{500},new float[]{500}));clean();assert GameActivity.clicks==clicks&&GameActivity.catalogClears==clears+1;
  }
  // Actual device injector timing/coordinates, including its stationary MOVE events and control poll.
  // Physical2340x1080 maps to game1170x540; UI scale does not change the gesture's pixel coordinates.
  android.view.View.width=2340;long previousSize=GameActivity.gameSize;GameActivity.gameSize=(540L<<32)|1170;
  for(int elapsed:new int[]{77,181})for(int lift:new int[]{0,1}){
   TouchLayer t=layer(256,2,2);GameActivity.events.clear();int clicks=GameActivity.clicks;
   t.onTouchEvent(event(0,0,new int[]{0},new float[]{1530},new float[]{350}));
   Handler.block(26);t.onTouchEvent(event(5,1,new int[]{0,1},new float[]{1530,1670},new float[]{350,350}));
   Handler.block((elapsed-26)/2);t.onTouchEvent(event(2,0,new int[]{0,1},new float[]{1530,1670},new float[]{350,350})
       .withHistory(new float[][]{{1533,1667}},new float[][]{{353,347}}));
   t.syncContext(GameActivity.context);t.syncToolToken(GameActivity.nativeTouchToolToken());t.pollCommands();
   Handler.block(elapsed-26-(elapsed-26)/2);
   t.onTouchEvent(event(6,lift,new int[]{0,1},new float[]{1530,1670},new float[]{350,350}));
   t.onTouchEvent(event(1,0,new int[]{lift==0?1:0},new float[]{lift==0?1670:1530},new float[]{350}));
   assert GameActivity.events.contains("key:72:true")&&GameActivity.clicks==clicks;clean();
  }
  android.view.View.width=2400;GameActivity.gameSize=previousSize;
  for(int reject=0;reject<6;reject++){
   TouchLayer t=layer(512,2,3);GameActivity.events.clear();t.onTouchEvent(one(0,500,500));
   Handler.block(reject==0?221:50);t.onTouchEvent(two(5,1,500,500,700,500));
   if(reject==1)t.onTouchEvent(two(2,0,501,530,701,530));
   if(reject==2)Handler.block(451);
   if(reject==3)GameActivity.generation++;
   if(reject==4)GameActivity.layoutEpoch++;
   if(reject==5){t.onTouchEvent(one(3,500,500));}
   t.onTouchEvent(two(6,0,500,500,700,500));t.onTouchEvent(event(1,0,new int[]{19},new float[]{700},new float[]{500}));
   assert GameActivity.events.stream().noneMatch(s->escaped(s))&&!GameActivity.events.contains("key:72:true");noExtra(t);
  }
  // Android can batch a pan that returns to its start into a single MOVE with intermediate history.
  TouchLayer batched=layer(256,2,2);GameActivity.events.clear();
  batched.onTouchEvent(one(0,500,500));Handler.block(26);batched.onTouchEvent(two(5,1,500,500,700,500));
  Handler.block(60);batched.onTouchEvent(two(2,0,500,500,700,500).withHistory(new float[][]{{550,750}},new float[][]{{500,500}}));
  batched.onTouchEvent(two(6,1,500,500,700,500));batched.onTouchEvent(one(1,500,500));
  assert GameActivity.events.stream().noneMatch(s->escaped(s));noExtra(batched);
  int[] zoom=new int[2];
  for(int n=0;n<2;n++){
   TouchLayer t=layer(n==0?64:4,2,0);int wheel=GameActivity.wheel;
   t.onTouchEvent(one(0,500,500));t.onTouchEvent(two(5,1,500,500,700,500));
   t.onTouchEvent(two(2,0,484,500,716,500));zoom[n]=GameActivity.wheel-wheel;noExtra(t);
  }
  assert zoom[0]==0&&zoom[1]==360&&GameActivity.cameraZoom>0;
  // Fractional moves accumulate complete wheel detents, pinned over the original scroll widget.
  TouchLayer t=layer(8,9,0);int wheel=GameActivity.wheel,clicks=GameActivity.clicks;
  t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,509));assert GameActivity.wheel==wheel;
  t.onTouchEvent(one(2,600,529));assert GameActivity.wheel==wheel;
  t.onTouchEvent(one(2,600,530));assert GameActivity.wheel==wheel+120;
  t.onTouchEvent(one(1,900,700));clean();assert GameActivity.clicks==clicks&&Math.round(GameActivity.x*2400)==600&&Math.round(GameActivity.y*1080)==500;
  t=layer(4,9,0);wheel=GameActivity.wheel;clicks=GameActivity.clicks;
  t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,609,501));assert GameActivity.wheel==wheel;
  t.onTouchEvent(one(2,629,502));assert GameActivity.wheel==wheel;
  t.onTouchEvent(one(2,630,502));assert GameActivity.wheel==wheel+120;
  t.onTouchEvent(one(2,630,900));assert GameActivity.wheel==wheel+120;
  t.onTouchEvent(one(1,630,900));clean();assert GameActivity.clicks==clicks;
  t=layer(8|1|1024,25,0);wheel=GameActivity.wheel;int wheelEvents=GameActivity.events.size();
  t.onTouchEvent(one(0,600,500));
  for(int y=501;y<=799;y++)t.onTouchEvent(one(2,600,y));
  assert GameActivity.wheel==wheel+9*120&&!GameActivity.mouse;
  int detents=0;for(int n=wheelEvents;n<GameActivity.events.size();n++)if(GameActivity.events.get(n).equals("wheel"))detents++;
  assert detents==9;t.onTouchEvent(one(3,600,799));clean();
  t=layer(8,25,0);wheel=GameActivity.wheel;wheelEvents=GameActivity.events.size();
  t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,680));
  assert GameActivity.wheel==wheel+6*120;
  detents=0;for(int n=wheelEvents;n<GameActivity.events.size();n++)if(GameActivity.events.get(n).equals("wheel"))detents++;
  assert detents==6;t.onTouchEvent(one(1,600,680));clean();
  t=layer(4,41,0);int scrolls=GameActivity.scrolls;wheel=GameActivity.wheel;clicks=GameActivity.clicks;
  t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,664,500));assert GameActivity.scrolls==scrolls+1;
  t.onTouchEvent(one(1,664,500));clean();assert GameActivity.clicks==clicks&&GameActivity.wheel==wheel;
  int infos=GameActivity.infos;t=layer(512,73,0);t.onTouchEvent(one(0,600,500));Handler.advance(449);assert GameActivity.infos==infos;
  Handler.advance(1);assert GameActivity.infos==infos+1;t.onTouchEvent(one(1,600,500));clean();assert GameActivity.clicks==clicks;
  t=layer(512,73,0);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,600,560));Handler.advance(500);t.onTouchEvent(one(1,600,560));clean();assert GameActivity.infos==infos+1&&GameActivity.clicks==clicks;
 }
 static void catalogInfoParity(){
  for(boolean cs:new boolean[]{false,true})for(int mode:new int[]{256,512}){
   TouchLayer t=layer(mode,65,cs?5:1);if(cs){t=new TouchLayer(new android.content.Context(),true);t.syncContext(mode);}
   int infos=GameActivity.infos,clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,600,500));Handler.advance(449);assert GameActivity.infos==infos;
   Handler.advance(1);assert GameActivity.infos==infos+1;Handler.advance(700);
   assert GameActivity.clicks==clicks&&!GameActivity.mouse:"hold never clicks or selects";
   t.onTouchEvent(one(2,700,400));t.onTouchEvent(one(1,700,400));clean();
   assert GameActivity.clicks==clicks&&GameActivity.infos==infos+1:"post-hold drag/release consumed";
   // A card adds no Java next-tap suppression: native same/other cell receives its click.
   for(int x:new int[]{600,800}){GameActivity.kind=65;tap(t,x,500);clean();assert GameActivity.clicks==++clicks;}
   GameActivity.kind=2;int points=GameActivity.csClicks;
   tap(t,1200,400);clean();
   assert cs?GameActivity.csClicks==points+1:GameActivity.clicks==clicks+1:"world cs="+cs+" points="+points+" now="+GameActivity.csClicks+" clicks="+clicks+" now="+GameActivity.clicks;
   noExtra(t);
   t=layer(mode,65,cs?5:1);if(cs){t=new TouchLayer(new android.content.Context(),true);t.syncContext(mode);}
   infos=GameActivity.infos;t.onTouchEvent(one(0,600,500));GameActivity.layoutEpoch++;
   Handler.advance(500);t.onTouchEvent(one(1,600,500));clean();assert GameActivity.infos==infos;
  }
 }
 static void settingsChord(){
  TouchLayer disabled=layer(64,2,0);int settingsBefore=GameActivity.settingsRequests;
  disabled.onTouchEvent(one(0,400,400));disabled.onTouchEvent(two(5,1,400,400,700,400));disabled.onTouchEvent(three(5,2));disabled.onTouchEvent(three(6,2));disabled.onTouchEvent(two(6,1,400,400,700,400));disabled.onTouchEvent(one(1,400,400));
  assert GameActivity.settingsRequests==settingsBefore;noExtra(disabled);

  for(int mode:new int[]{0,16,64}){
   TouchLayer t=layer(mode,0,0);int requests=GameActivity.settingsRequests,clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,400,400));Handler.block(100);t.onTouchEvent(two(5,1,400,400,700,400));Handler.block(100);t.onTouchEvent(three(5,2));Handler.block(100);t.onTouchEvent(three(6,2));t.onTouchEvent(two(6,1,400,400,700,400));t.onTouchEvent(one(1,400,400));assert GameActivity.settingsRequests==requests&&GameActivity.clicks==clicks;clean();
  }
  for(int cancel:new int[]{0,1,2}){
   TouchLayer t=layer(0,0,0);int requests=GameActivity.settingsRequests;t.onTouchEvent(one(0,400,400));t.onTouchEvent(two(5,1,400,400,700,400));t.onTouchEvent(three(5,2));
   if(cancel==0)t.onTouchEvent(one(3,400,400));else{if(cancel==1)Handler.block(751);else t.onTouchEvent(event(2,0,new int[]{7,19,31},new float[]{500,700,1000},new float[]{400,400,400}));t.onTouchEvent(three(6,2));t.onTouchEvent(two(6,1,400,400,700,400));t.onTouchEvent(one(1,400,400));}assert GameActivity.settingsRequests==requests;noExtra(t);
  }
 }
 static void floorGestures(){
  for(boolean cs:new boolean[]{false,true})for(int mode:new int[]{128,256,512})for(int direction:new int[]{-1,1})for(int lift=0;lift<3;lift++){
   TouchLayer t=layer(mode,2,1);if(cs){t=new TouchLayer(new android.content.Context(),true);t.syncContext(mode);}
   GameActivity.events.clear();int clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,400,400));Handler.block(40);t.onTouchEvent(two(5,1,400,400,700,400));
   Handler.block(40);t.onTouchEvent(three(5,2));
   MotionEvent move=event(2,0,new int[]{7,19,31},new float[]{400,700,1000},new float[]{400+direction*90,400+direction*100,400+direction*110});
   t.onTouchEvent(move);t.onTouchEvent(move);int key=direction<0?33:34;
   assert GameActivity.events.stream().filter(s->s.equals("key:"+key+":true")).count()==1;
   t.onTouchEvent(event(6,lift,new int[]{7,19,31},new float[]{400,700,1000},new float[]{300,300,300}));
   int[] rest=lift==0?new int[]{19,31}:lift==1?new int[]{7,31}:new int[]{7,19};
   t.onTouchEvent(event(2,0,rest,new float[]{600,900},new float[]{600,600}));
   t.onTouchEvent(event(6,1,rest,new float[]{600,900},new float[]{600,600}));
   t.onTouchEvent(event(1,0,new int[]{rest[0]},new float[]{600},new float[]{600}));clean();
   assert GameActivity.clicks==clicks&&GameActivity.events.stream().noneMatch(s->s.startsWith("button:"));noExtra(t);
  }
  for(boolean cs:new boolean[]{false,true})for(int reject=0;reject<8;reject++){
   TouchLayer t=layer(reject==0?64:128,2,1);if(cs){t=new TouchLayer(new android.content.Context(),true);t.syncContext(reject==0?64:128);}
   GameActivity.events.clear();
   t.onTouchEvent(one(0,400,400));if(reject==1)Handler.block(251);
   t.onTouchEvent(two(5,1,400,400,700,400));if(reject==2)t.onTouchEvent(two(2,0,400,420,700,420));
   t.onTouchEvent(three(5,2));
   if(reject==3)GameActivity.layoutEpoch++;
   if(reject==4)GameActivity.context=2;
   if(reject==5)t.onTouchEvent(event(5,3,new int[]{7,19,31,55},new float[]{400,700,1000,1200},new float[]{400,400,400,400}));
   t.onTouchEvent(event(2,0,new int[]{7,19,31},new float[]{reject==6?600:400,700,1000},new float[]{300,reject==7?500:300,300}));
   assert !GameActivity.events.contains("key:33:true")&&!GameActivity.events.contains("key:34:true"):"floor reject "+reject;noExtra(t);
  }
 }
 static void gestureSafety(){
  // A second touch can begin a camera gesture before the delayed first world tap has fired.
  for(int mode:new int[]{64,128}){
   TouchLayer t=layer(mode,2,1);int clicks=GameActivity.clicks;tap(t,500,500);
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(two(5,1,600,500,900,500));
   t.onTouchEvent(two(2,0,500,550,1000,550));t.onTouchEvent(two(6,1,500,550,1000,550));
   t.onTouchEvent(one(1,500,550));clean();assert GameActivity.clicks==clicks;noExtra(t);
  }
  // Native interaction-menu entries and ordinary buttons commit only an unmoved tap.
  for(int kind:new int[]{1,129}){
   TouchLayer t=layer(128,kind,1);int clicks=GameActivity.clicks;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,700,550));t.onTouchEvent(one(1,700,550));clean();
   assert GameActivity.clicks==clicks&&!GameActivity.mouse;noExtra(t);
  }
  TouchLayer chooser=layer(8,257,0);int scrolls=GameActivity.scrolls,clicks=GameActivity.clicks;
  chooser.onTouchEvent(one(0,1550,500));
  for(int x=1500;x>=950;x-=50)chooser.onTouchEvent(one(2,x,500));
  chooser.onTouchEvent(one(2,1700,500));chooser.onTouchEvent(one(1,1700,500));clean();
  assert GameActivity.scrolls==scrolls+1&&GameActivity.clicks==clicks;
  chooser.onTouchEvent(one(0,950,500));chooser.onTouchEvent(one(2,1550,500));chooser.onTouchEvent(one(1,1550,500));clean();
  assert GameActivity.scrolls==scrolls+2&&GameActivity.clicks==clicks;noExtra(chooser);
 }
 static void controller(){
  assert GamepadLayer.normalize(Float.NaN,0)==0&&GamepadLayer.normalize(.1f,0)==0;
  assert Math.abs(GamepadLayer.normalize(.58f,0)-.25f)<.0001f;
  assert GamepadLayer.normalize(-1,0)==-1&&GamepadLayer.normalize(5,0)==1;
  TouchLayer t=layer(128,1,0);int clicks=GameActivity.clicks;t.controllerClick(.3f,.4f,false);clean();assert GameActivity.clicks==clicks+1;
  t=layer(128,1,0);clicks=GameActivity.clicks;t.controllerClick(.3f,.4f,true);clean();assert GameActivity.clicks==clicks;
  t=layer(128,2,0);t.controllerClick(.3f,.4f,true);clean();assert GameActivity.clicks==clicks;
  t=layer(256,2,2);t.controllerClick(.3f,.4f,false);clean();assert t.canUseObjectPreview()&&GameActivity.clicks==clicks;
  t.controllerClick(.3f,.4f,false);clean();assert GameActivity.clicks==clicks+1;
  t=layer(64,41,0);int scrolls=GameActivity.scrolls;t.controllerScroll(.3f,.4f,1);assert GameActivity.scrolls==scrolls+1;clean();
 }
 static void actualActivity(){
  GameActivity a=new GameActivity();GameActivity.active=a;a.showTouchSettings();assert a.settingsDialog!=null&&a.settingsDialog.theme==1234&&a.scaleStatus.context!=a&&a.scaleStatus.textColor==0xff000000;int calls=GameActivity.scaleCalls;SeekBar s=SeekBar.latest;
  assert a.settingsDialog.view instanceof ScrollView&&((ScrollView)a.settingsDialog.view).child instanceof LinearLayout&&((ScrollView)a.settingsDialog.view).context==a.scaleStatus.context;
  s.listener.onProgressChanged(s,150,true);s.listener.onProgressChanged(s,180,true);assert GameActivity.scaleCalls==calls;
  s.listener.onStopTrackingTouch(s);assert GameActivity.scaleCalls==calls+1&&GameActivity.uiScale==280;a.settingsDialog.dismiss();assert GameActivity.scaleCalls==calls+1;
  a.showTouchSettings();s=SeekBar.latest;GameActivity.scaleAccept=false;calls=GameActivity.scaleCalls;s.listener.onProgressChanged(s,150,true);s.listener.onStopTrackingTouch(s);a.settingsDialog.dismiss();assert GameActivity.scaleCalls==calls+1;GameActivity.scaleAccept=true;
  GameActivity.uiScale=200;GameActivity.scaleApply=false;a.showTouchSettings();s=SeekBar.latest;calls=GameActivity.scaleCalls;int noticeCount=GameActivity.notices;
  s.listener.onProgressChanged(s,200,true);s.listener.onStopTrackingTouch(s);assert GameActivity.scaleCalls==calls+1&&GameActivity.uiScale==200;
  a.settingsDialog.dismiss();assert GameActivity.scaleCalls==calls+1&&GameActivity.notices==noticeCount+1;assert GameActivity.lastNotice.contains("300%")&&GameActivity.lastNotice.contains("200%");GameActivity.scaleApply=true;
  a.showTouchSettings();noticeCount=GameActivity.notices;a.settingsDialog.dismiss();assert GameActivity.notices==noticeCount;
  // Real full-value editor methods prefill Cyrillic and permit replacing with the empty string.
  byte[] original=GameActivity.original;GameActivity.original=new byte[129];java.util.Arrays.fill(GameActivity.original,(byte)65);a.showTextEditor(.25f,.4f);assert a.textDialog!=null&&a.textEditor.getText().length()==129:"a long original text stays whole";a.textDialog.dismiss();assert a.textDialog==null;GameActivity.original=original;
  a.showTextEditor(.25f,.4f);assert a.textEditor.getText().equals("Сенсор")&&a.textDialog.theme==1234&&a.textEditor.context!=a&&a.textEditor.textColor==0xff000000;calls=GameActivity.cancels;a.onWindowFocusChanged(false);assert GameActivity.cancels==calls;
  assert (a.textEditor.imeOptions&33554432)!=0;a.textEditor.setText("");GameActivity.replaceReceipt=2;assert a.textEditor.editorAction.action(null,6,null);assert GameActivity.replaced.length==0&&a.textDialog==null;
  a.showTextEditor(.25f,.4f);a.textEditor.setText("Анна");GameActivity.replaceReceipt=(42L<<32)|1;int replaces=GameActivity.replaces;a.textDialog.positive.click();assert a.textSerial==42&&!a.textDialog.positive.enabled;
  a.handleTextReceipt((42L<<32)|1);assert GameActivity.replaces==replaces+1;a.onPause();a.onResume();assert a.textSerial==42;
  a.handleTextReceipt((41L<<32)|2);assert a.textSerial==42;a.handleTextReceipt((42L<<32)|4);assert a.textSerial==0&&a.textEditor.getText().equals("Анна")&&a.textEditor.error!=null;
  a.textDialog.cancel();assert a.textDialog==null;int shows=android.view.inputmethod.InputMethodManager.shows;Handler.advance(0);assert android.view.inputmethod.InputMethodManager.shows==shows;
  // Actual owner callbacks retire A before B, preserving B's native held slider and pending UI pulse.
  GameActivity.context=4;GameActivity.kind=5;GameActivity.tool=0;GameActivity b=new GameActivity();b.claim();GameActivity.active=b;b.touch.setBlocked(false);
  b.touch.onTouchEvent(one(0,600,500));b.touch.onTouchEvent(one(2,700,500));assert GameActivity.mouse;calls=GameActivity.cancels;
  a.onPause();a.onWindowFocusChanged(false);a.onDestroy();a.touch.onTouchEvent(one(3,500,500));a.touch.onSizeChanged(2400,1080,2400,1080);assert GameActivity.mouse&&GameActivity.cancels==calls;
  b.touch.onTouchEvent(one(1,700,500));clean();int beforeClicks=GameActivity.clicks;tap(b.touch,400,300);a.touch.onTouchEvent(one(3,500,500));a.touch.onSizeChanged(2400,1080,2400,1080);Handler.advance(50);assert GameActivity.mouse&&GameActivity.clicks==beforeClicks+1;Handler.advance(90);assert !GameActivity.mouse;
  b.showTextEditor(.25f,.4f);calls=GameActivity.cancels;a.cancelTextSession();a.onWindowFocusChanged(false);assert GameActivity.cancels==calls;b.textDialog.cancel();
  android.view.Surface sa=new android.view.Surface(),sb=new android.view.Surface();a.surfaceCreated(()->sa);b.surfaceCreated(()->sb);assert GameActivity.currentSurface==sb;a.surfaceDestroyed(()->sa);assert GameActivity.currentSurface==sb;b.surfaceDestroyed(()->sb);assert GameActivity.currentSurface==null;
  b.onDestroy();GameActivity.active=null;
  GameActivity failed=new GameActivity();failed.started=false;failed.touch=new TouchLayer(failed,false);GameActivity.active=failed;
  int nativeCancels=GameActivity.cancels,nativeSurfaces=GameActivity.surfaceCalls,nativePauses=GameActivity.pauseCalls;
  GameActivity.engineOwner=failed;
  failed.onResume();failed.onWindowFocusChanged(true);failed.backupWorker=Thread.currentThread();
  failed.onBackPressed();assert Thread.interrupted();failed.backupWorker=null;
  assert failed.startupCancelled&&!failed.started&&GameActivity.engineOwner==failed;
  GameActivity.engineOwner=null;
  failed.onWindowFocusChanged(false);failed.cancelTextSession();failed.surfaceCreated(()->sa);failed.surfaceDestroyed(()->sa);failed.onPause();failed.onDestroy();
  assert GameActivity.cancels==nativeCancels&&GameActivity.surfaceCalls==nativeSurfaces&&GameActivity.pauseCalls==nativePauses;
 }
 static void platform(){
  GameActivity a=new GameActivity();a.createObjectControls(new FrameLayout(a));
  android.view.WindowInsets safe=new android.view.WindowInsets(80,0,5,12);a.applySafeInsets(safe);
  FrameLayout.LayoutParams height=(FrameLayout.LayoutParams)a.heightControls.getLayoutParams();assert height.rightMargin==13&&height.topMargin==8;
  FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)a.objectControls.getLayoutParams();assert p.leftMargin==80&&p.rightMargin==13&&p.bottomMargin==12;
  FrameLayout.LayoutParams help=(FrameLayout.LayoutParams)a.helpButton.getLayoutParams();assert help.width==52&&help.height==48&&help.gravity==(android.view.Gravity.RIGHT|android.view.Gravity.TOP);
  assert help.leftMargin==80&&help.rightMargin==13&&help.topMargin==8&&help.bottomMargin==12;
  safe=new android.view.WindowInsets(0,2,80,0);safe.corners[0]=new android.view.RoundedCorner(100);safe.corners[3]=new android.view.RoundedCorner(50);a.applySafeInsets(safe);
  assert p.leftMargin==30&&p.topMargin==30&&p.rightMargin==88&&p.bottomMargin==15;
  assert help.leftMargin==30&&help.topMargin==38&&help.rightMargin==88&&help.bottomMargin==15;
  android.os.Build.VERSION.SDK_INT=30;a.applySafeInsets(safe);assert p.leftMargin==0&&p.topMargin==2&&p.bottomMargin==0;android.os.Build.VERSION.SDK_INT=29;safe.cutout=new android.view.DisplayCutout(90,4,1,17);a.applySafeInsets(safe);
  assert p.leftMargin==90&&p.topMargin==4&&p.rightMargin==88&&p.bottomMargin==17;
  assert help.leftMargin==90&&help.topMargin==12&&help.rightMargin==88&&help.bottomMargin==17;
  safe.cutout=null;a.applySafeInsets(safe);assert p.leftMargin==0&&p.topMargin==2&&p.bottomMargin==0;
  android.os.Build.VERSION.SDK_INT=36;
  assert GameActivity.userdataName(null).equals("userdata");assert GameActivity.userdataName("userdata-qa-audit-20261104").equals("userdata-qa-audit-20261104");
  for(String bad:new String[]{"", "userdata", "../userdata", "userdata-qa-../userdata", "userdata-qa-", "userdata-qa-a/b", "userdata-qa-a\\b"}){
   boolean rejected=false;try{GameActivity.userdataName(bad);}catch(IllegalArgumentException e){rejected=true;}assert rejected:bad;
  }
  android.view.Display.Mode m=new android.view.Display.Mode(2400,1080,60);
  android.view.Display display=new android.view.Display(m,m,new android.view.Display.Mode(2400,1080,59.94f),new android.view.Display.Mode(2400,1080,120),new android.view.Display.Mode(2400,1080,40),new android.view.Display.Mode(1920,1080,144),new android.view.Display.Mode(2400,1080,25));
  assert GameActivity.displayRates(display).equals("40,60,120");
 }
 static void heightPickup(){
  for(int change=0;change<7;change++){
   TouchLayer t=layer(256,2,1);tap(t,600,500);Handler.advance(140);
   if(change==0)GameActivity.context=512;
   if(change==1)GameActivity.layoutEpoch++;
   if(change==2)GameActivity.gameSize++;
   if(change==3)android.view.View.width--;
   if(change==4)android.view.View.height--;
   if(change==5){t.setBlocked(true);t.setBlocked(false);}
   if(change==6)t.releaseAll();
   GameActivity.tool=2;GameActivity.generation++;
   t.syncToolToken(GameActivity.nativeTouchToolToken());
   assert !t.canUseObjectPreview():"Cancelled or stale Hand anchor must not be adopted";
   t.releaseAll();clean();android.view.View.width=2400;android.view.View.height=1080;
   GameActivity.gameSize=(1080L<<32)|2400;
  }
  for(int early=0;early<2;early++){
   TouchLayer t=layer(256,2,1);tap(t,600,500);Handler.advance(50);
   assert GameActivity.mouse;
   if(early==0)Handler.advance(90);
   GameActivity.tool=2;GameActivity.generation++;
   t.syncToolToken(GameActivity.nativeTouchToolToken());
   if(early==1){assert GameActivity.mouse;Handler.advance(90);}
   assert t.canUseObjectPreview():"Hand pickup must provide the original world anchor";
   int calls=GameActivity.heightCalls;t.heightObjectPreview(1);
   assert GameActivity.heightCalls==calls+1&&GameActivity.heightDirection==1;
   assert Math.round(GameActivity.x*2400)==600&&Math.round(GameActivity.y*1080)==500;
   t.releaseAll();assert !t.canUseObjectPreview();clean();
  }
 }
 static void heightButtons(){
  GameActivity a=new GameActivity();GameActivity.active=a;GameActivity.context=256;GameActivity.tool=2;GameActivity.kind=2;
  a.touch.syncContext(256);a.touch.syncToolToken(GameActivity.nativeTouchToolToken());
  a.createObjectControls(a.root);tap(a.touch,600,500);a.refreshObjectControls();
  assert a.heightControls.visibility==0&&a.raiseButton.enabled;
  int calls=GameActivity.heightCalls;a.raiseButton.performClick();assert GameActivity.heightCalls==calls+1&&GameActivity.heightDirection==1;
  a.lowerButton.performClick();assert GameActivity.heightCalls==calls+2&&GameActivity.heightDirection==-1;
  GamePreferences.objectHeightButtons(false);a.refreshObjectControls();assert a.heightControls.visibility==8;
  a.raiseButton.performClick();assert GameActivity.heightCalls==calls+2;GamePreferences.objectHeightButtons(true);
  GameActivity.heightCapable=false;a.refreshObjectControls();assert a.heightControls.visibility==8;
  a.touch.heightObjectPreview(1);assert GameActivity.heightCalls==calls+2;GameActivity.heightCapable=true;
  a.refreshObjectControls();calls=GameActivity.heightCalls;
  GameActivity.heightReply=(42L<<32)|1;a.raiseButton.performClick();assert GameActivity.heightCalls==calls+1;
  a.touch.heightObjectPreview(1);assert GameActivity.heightCalls==calls+1;
  GameActivity.rotateStatus=(42L<<32)|2;a.touch.pollCommands();assert a.touch.canUseObjectPreview();
  GameActivity.heightReply=2;calls=GameActivity.heightCalls;
  a.raiseButton.touchListener.touch(a.raiseButton,one(0,10,10));assert GameActivity.heightCalls==calls+1;
  Handler.advance(399);assert GameActivity.heightCalls==calls+1;
  Handler.advance(1);assert GameActivity.heightCalls==calls+2;
  Handler.advance(150);assert GameActivity.heightCalls==calls+3;
  a.raiseButton.touchListener.touch(a.raiseButton,one(1,10,10));Handler.advance(600);assert GameActivity.heightCalls==calls+3;
  a.lowerButton.touchListener.touch(a.lowerButton,one(0,10,10));calls=GameActivity.heightCalls;
  GameActivity.generation++;Handler.advance(400);assert GameActivity.heightCalls==calls&&a.heightRepeat==null;
  GameActivity.context=128;a.refreshObjectControls();assert a.heightControls.visibility==8;
  a.firstFrame=true;GameActivity.context=512;a.refreshObjectControls();assert shown(a);
  a.buildButtons.remove.performClick();assert BuildButtons.latched()&&GameActivity.keys[0x11];
  GameActivity.context=256;a.refreshObjectControls();assert !shown(a)&&!BuildButtons.latched()&&!GameActivity.keys[0x11];
  GameActivity.context=512;a.refreshObjectControls();a.buildButtons.remove.performClick();assert GameActivity.keys[0x11];
  a.onWindowFocusChanged(false);assert !BuildButtons.latched()&&!GameActivity.keys[0x11];
  a.onWindowFocusChanged(true);a.refreshObjectControls();a.buildButtons.remove.performClick();GameActivity.context=0;a.refreshObjectControls();assert !shown(a)&&!GameActivity.keys[0x11];
  castawayCtrl();townDecoration();townPlacement();townCheckMark();castawayWall();backEndsHeld();castawayWidget();buildToolChanges();latchedShortcuts();latchedDragCancel();
 }
 /** The games ignore their shortcuts while Ctrl or Shift is held: Back and the port's own keys let a latched button go first. */
 static void latchedShortcuts(){
  for(boolean stories:new boolean[]{false,true})for(int button=0;button<2;button++)for(int way=0;way<2;way++){
   GameActivity.castaway=stories;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,stories);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
   GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation=91;GameActivity.buildTool=3;a.refreshObjectControls();
   a.touch.syncContext(512);a.touch.syncToolToken(GameActivity.nativeTouchToolToken());
   Button chosen=button==0?a.buildButtons.remove:a.buildButtons.area;int modifier=button==0?0x11:0x10;
   chosen.performClick();assert GameActivity.keys[modifier]&&chosen.isSelected();GameActivity.events.clear();
   if(way==0)a.touch.back();else a.touch.controllerKey(0x21);
   int up=GameActivity.events.indexOf("key:"+modifier+":false"),down=-1;
   for(int n=0;n<GameActivity.events.size()&&down<0;n++)if(GameActivity.events.get(n).matches("key:\\d+:true"))down=n;
   assert up>=0&&up<down&&!GameActivity.keys[modifier]&&!BuildButtons.latched():"a latched button swallows "+(way==0?"Back":"a shortcut")+" stories="+stories+" "+GameActivity.events;
   a.refreshObjectControls();assert !chosen.isSelected():"the released button still looks latched";
   Handler.advance(200);
  }
  GameActivity.castaway=false;GameActivity.buildTool=0;GameActivity.tool=1;GameActivity.generation=1;clean();
 }
 /** The command that cancels a held wall, floor or deck drag: a second finger and a takeover of the input. It does not depend on a latched Ctrl or Shift, and the button stays latched. */
 static void latchedDragCancel(){
  for(boolean stories:new boolean[]{false,true})for(int button=0;button<2;button++)for(int way=0;way<2;way++){
   GameActivity.castaway=stories;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,stories);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
   GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation++;GameActivity.buildTool=3;a.refreshObjectControls();
   TouchLayer t=a.touch;t.syncContext(512);t.syncToolToken(GameActivity.nativeTouchToolToken());
   (button==0?a.buildButtons.remove:a.buildButtons.area).performClick();int modifier=button==0?0x11:0x10;assert GameActivity.keys[modifier];
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert GameActivity.mouse&&GameActivity.keys[modifier]:"the drag draws with the latched button "+GameActivity.events;
   GameActivity.events.clear();
   if(way==0)t.onTouchEvent(two(5,1,800,550,900,700));else t.releaseFingerInput();
   int up=GameActivity.events.indexOf("key:"+modifier+":false"),escape=GameActivity.events.indexOf("key:539:true"),lift=-1;
   for(int n=0;n<GameActivity.events.size()&&lift<0;n++)if(GameActivity.events.get(n).startsWith("button:false"))lift=n;
   assert up<0&&BuildButtons.latched()&&escape>=0&&escape<lift&&!GameActivity.mouse:"Cancel with a latched button held does not cancel the drag stories="+stories+" way="+way+" "+GameActivity.events;
   t.releaseAll();a.refreshObjectControls();a.buildButtons.release();Handler.advance(200);
  }
  GameActivity.castaway=false;GameActivity.buildTool=0;GameActivity.tool=1;GameActivity.generation=1;clean();
 }
 /** Real tool identity, shared semantic modes and a capture gap in both Activity families. */
 static void buildToolChanges(){
  for(boolean stories:new boolean[]{false,true}){
   GameActivity.castaway=stories;GameActivity a=new GameActivity();GameActivity.active=a;
   a.touch=new TouchLayer(a,stories);a.createObjectControls(a.root);a.firstFrame=true;
   GameActivity.context=512;GameActivity.buildTool=1;GameActivity.buildIdentity++;a.refreshObjectControls();
   for(int change=0;change<2;change++){
    a.buildButtons.remove.performClick();a.buildButtons.area.performClick();assert GameActivity.keys[0x11]&&GameActivity.keys[0x10];
    if(change==0)GameActivity.buildTool=2; // Floor -> Wallpaper, both support both modifiers
    GameActivity.buildIdentity++;a.refreshObjectControls();
    assert !GameActivity.keys[0x11]&&!GameActivity.keys[0x10]:"real tool change must release both keys, even within one semantic mode";
   }
   a.buildButtons.remove.performClick();a.buildButtons.area.performClick();
   int originalTool=GameActivity.tool;long originalGeneration=GameActivity.generation;
   GameInput.nativeMouseButton(0,true);GameActivity.tool=0;GameActivity.generation=0;
   if(stories)GameActivity.context=0;
   for(int tick=0;tick<5;tick++){Handler.advance(32);a.refreshObjectControls();assert GameActivity.keys[0x11]&&GameActivity.keys[0x10]:"own press token 0";}
   GameInput.nativeMouseButton(0,false);GameActivity.context=512;GameActivity.tool=originalTool;GameActivity.generation=originalGeneration+1;
   a.refreshObjectControls();assert GameActivity.keys[0x11]&&GameActivity.keys[0x10]:"same tool after capture, even with a new touch nonce";
   a.buildButtons.release();GameActivity.castaway=false;
  }
 }
 /** The check mark follows the decoration in the hand and the cursor, whatever number the engine gives them meanwhile. */
 static void townCheckMark(){
  if(!GameInput.attached(null))return;
  for(boolean castaway:new boolean[]{false,true}){
   GameActivity.castaway=castaway;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,castaway);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
   GameActivity.context=64;GameActivity.kind=2;GameActivity.tool=7;GameActivity.csClicks=0;String game=castaway?" Castaway":" Legacy";
   for(int state=2;state<4;state++){ // A camera move, then Home or Options: the same one has another token and the cursor is still elsewhere.
    GameActivity.decoration=100<<2|1;a.refreshObjectControls();GameActivity.decoration=101<<2|state;a.refreshObjectControls();
    tap(a.touch,600,500);clean();a.refreshObjectControls();assert a.placeButton.enabled;
    a.touch.onTouchEvent(one(0,600,500));a.touch.onTouchEvent(two(5,1,600,500,900,500));a.touch.onTouchEvent(two(2,0,650,520,950,520));
    a.touch.onTouchEvent(two(6,1,650,520,950,520));a.touch.onTouchEvent(one(1,650,520));clean();a.refreshObjectControls();assert !a.placeButton.enabled;
    int clicks=GameActivity.clicks;GameActivity.decoration=102<<2|state;a.refreshObjectControls();
    assert !a.placeButton.enabled:"a new layout turns the check mark on after a camera move, state="+state+game;
    a.placeButton.performClick();clean();assert GameActivity.clicks==clicks;
    tap(a.touch,700,400);clean();a.refreshObjectControls();assert a.placeButton.enabled:"the next tap, state="+state+game;
   }
   for(int late=0;late<4;late++){ // A tap or a drag before the next copy has its token: still the old one, or none while the button is down.
    GameActivity.decoration=110<<2|1;a.refreshObjectControls();GameActivity.decoration=111<<2|2;a.refreshObjectControls();
    tap(a.touch,600,500);clean();a.refreshObjectControls();int clicks=GameActivity.clicks;
    a.placeButton.performClick();Handler.advance(100);if((late&1)!=0)GameActivity.decoration=0;
    a.touch.onTouchEvent(one(0,800,400));if(late>1)a.touch.onTouchEvent(one(2,900,420));
    a.refreshObjectControls();GameActivity.decoration=112<<2|2;if(late>1)a.touch.onTouchEvent(one(2,1000,450));
    a.touch.onTouchEvent(one(1,late>1?1000:800,late>1?450:400));Handler.advance(20);a.refreshObjectControls();
    assert GameActivity.clicks==clicks+1&&a.placeButton.enabled:"a finger right after the check mark leaves it off, case="+late+game;
    GameActivity.events.clear();a.placeButton.performClick();clean();
    assert GameActivity.clicks==clicks+2&&GameActivity.events.contains(late>1?"button:true:1000:450":"button:true:800:400"):"the second copy, case="+late+game+GameActivity.events;
   }
   GameActivity.decoration=120<<2|1;a.refreshObjectControls();GameActivity.decoration=121<<2|2;a.refreshObjectControls();
   tap(a.touch,600,500);clean();a.refreshObjectControls();int clicks=GameActivity.clicks;
   a.placeButton.performClick();Handler.advance(120);a.refreshObjectControls(); // The click is over, but the game has had no frame for it.
   assert !a.placeButton.enabled:"a second check mark in a long frame"+game;
   a.placeButton.performClick();clean();a.refreshObjectControls();
   assert GameActivity.clicks==clicks+1&&a.placeButton.enabled:"a refused place keeps the decoration and its check mark"+game+" clicks="+(GameActivity.clicks-clicks);
   GameActivity.events.clear();tap(a.touch,700,300);Handler.advance(400);
   assert java.util.Collections.frequency(GameActivity.events,"warp")==2&&GameActivity.clicks==clicks+1&&Math.round(GameActivity.x*2400)==700:"the item's description takes the first move"+game+GameActivity.events;
   GameActivity.events.clear();tap(a.touch,700,300);a.touch.onTouchEvent(one(0,800,350));Handler.advance(400);
   assert java.util.Collections.frequency(GameActivity.events,"warp")==2&&Math.round(GameActivity.x*2400)==800:"the late move of an old tap"+game+GameActivity.events;
   a.touch.onTouchEvent(one(1,800,350));clean();
  }
  GameActivity.castaway=false;GameActivity.decoration=0;GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=1;GameActivity.generation=1;GameActivity.csClicks=0;clean();
 }
 /** Castaway, Pet and Life Stories: the manager takes the mouse for a wall drag, so the mode and the tool read 0 until the finger lifts. */
 static void castawayWall(){
  // A selected covering leaves through the original Hand, with no Escape/drawer.
  for(int covering:new int[]{1,2}){
   TouchLayer paper=new TouchLayer(new android.content.Context(),true);
   GameActivity.context=512;GameActivity.tool=3;GameActivity.fillKind=covering;GameActivity.generation++;
   paper.syncContext(512);GameActivity.events.clear();int requests=GameActivity.toolMenuRequests,clears=GameActivity.catalogClears;
   paper.back();Handler.advance(200);
   assert GameActivity.toolMenuRequests==requests+1&&GameActivity.lastToolMenuAction==0&&GameActivity.catalogClears==clears+1;
   assert GameActivity.events.indexOf("catalog-clear")<GameActivity.events.indexOf("tool-menu:0"):GameActivity.events;
   assert GameActivity.events.stream().noneMatch(s->s.startsWith("key:27:")):GameActivity.events;
   paper.releaseAll();GameActivity.fillKind=0;
  }
  // The Cancel button of a carried object ends only the carrying; Back is the player's own Escape.
  TouchLayer own=new TouchLayer(new android.content.Context(),true);GameActivity.context=256;GameActivity.kind=2;GameActivity.tool=2;GameActivity.generation=77;own.syncContext(256);
  own.onTouchEvent(one(0,600,500));own.onTouchEvent(one(2,890,610));own.onTouchEvent(one(1,890,610));GameActivity.events.clear();assert own.canUseObjectPreview();
  own.cancelObjectPreview();assert GameActivity.events.contains("key:539:true")&&GameActivity.events.stream().noneMatch(s->s.startsWith("key:27:")):GameActivity.events;Handler.advance(200);
  GameActivity.events.clear();own.back();assert GameActivity.events.contains("key:27:true"):GameActivity.events;Handler.advance(200);own.releaseAll();clean();
  // Legacy: no button is held, its Escape is the same command and also clears the chosen catalogue item of the game's panel.
  own=layer(256,2,2);own.onTouchEvent(one(0,600,500));own.onTouchEvent(one(2,890,610));own.onTouchEvent(one(1,890,610));GameActivity.events.clear();assert own.canUseObjectPreview();
  own.cancelObjectPreview();assert GameActivity.events.contains("key:27:true")&&GameActivity.events.stream().noneMatch(s->s.startsWith("key:539:")):GameActivity.events;Handler.advance(200);own.releaseAll();clean();
  // The newer games act on Escape at once: a Back right after a drag must not reach them in the frame of its release.
  for(int end=0;end<3;end++){
   own=new TouchLayer(new android.content.Context(),true);GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation++;own.syncContext(512);own.syncToolToken(GameActivity.nativeTouchToolToken());
   Handler.advance(1000);own.onTouchEvent(one(0,600,500));own.onTouchEvent(one(2,800,550));assert GameActivity.mouse;GameActivity.events.clear();
   if(end==0)own.onTouchEvent(two(5,1,800,550,1000,650));else own.onTouchEvent(one(end==1?3:1,800,550));
   own.back();assert !GameActivity.mouse&&GameActivity.events.stream().noneMatch(s->s.startsWith("key:27:")):"Back in the frame of the release "+end+" "+GameActivity.events;
   Handler.advance(400);assert GameActivity.events.contains("key:27:true")==(end==2):"Back after the drag "+end+" "+GameActivity.events;
   GameActivity.events.clear();own.back();assert GameActivity.events.contains("key:27:true"):GameActivity.events;Handler.advance(200);own.releaseAll();clean();
  }
  // Quick taps with a build tool, or a touch right after "Place": the next finger ends the click of the last one, it does not cancel it.
  // It may come before the press of the last one (50 ms after the finger is up) or before its release.
  for(int quick:new int[]{3,2})for(int wait:new int[]{20,70}){
   own=layer(quick==2?256:512,2,quick);tap(own,600,500);if(quick==2)own.placeObjectPreview();GameActivity.events.clear();
   Handler.advance(wait);assert GameActivity.mouse==(wait==70);own.onTouchEvent(one(0,640,500));
   int down=GameActivity.events.indexOf("button:true:600:500"),up=GameActivity.events.indexOf("button:false:600:500");
   assert down>=0&&up>down&&!GameActivity.mouse&&GameActivity.events.stream().noneMatch(s->escaped(s)):"the next touch cancels the last tap "+quick+" "+wait+" "+GameActivity.events;
   own.onTouchEvent(one(3,640,500));Handler.advance(200);own.releaseAll();clean();
  }
  // Back while a tool draws ends the drag and sends no key of its own: that key would change the tool before the game hands out the release. The next Back does.
  for(boolean stories:new boolean[]{false,true}){
   own=stories?new TouchLayer(new android.content.Context(),true):layer(512,2,7);if(stories){GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation++;own.syncContext(512);}
   own.syncToolToken(GameActivity.nativeTouchToolToken());own.onTouchEvent(one(0,600,500));own.onTouchEvent(one(2,800,550));assert GameActivity.mouse;GameActivity.events.clear();own.back();Handler.advance(200);
   assert GameActivity.events.get(0).equals("key:539:true")&&GameActivity.events.get(1).startsWith("button:false")&&GameActivity.events.stream().noneMatch(e->e.startsWith("key:27:")):stories+" "+GameActivity.events;
   own.onTouchEvent(one(1,800,550));own.back();assert GameActivity.events.contains("key:27:true"):stories+" "+GameActivity.events;Handler.advance(200);own.releaseAll();clean();
  }
  Handler.advance(200);own.releaseAll();clean();
  for(int end=0;end<4;end++){
   GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=3;GameActivity.generation=77;GameActivity.mouse=false;
   TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(512);t.syncToolToken(GameActivity.nativeTouchToolToken());
   GameActivity.events.clear();int pans=GameActivity.cameraCommands;
   t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));
   assert GameActivity.mouse&&GameActivity.events.contains("button:true:600:500")&&GameActivity.cameraCommands==pans:"a wall drag must draw, not pan "+GameActivity.events;
   GameActivity.context=0;GameActivity.tool=0;GameActivity.generation=0;
   for(int n=0;n<20;n++){t.syncContext(0);t.syncToolToken(0);Handler.advance(32);}
   assert GameActivity.mouse&&GameActivity.events.stream().noneMatch(s->escaped(s)):"the own press must not cancel the wall "+GameActivity.events;
   t.onTouchEvent(one(2,900,600));assert GameActivity.events.get(GameActivity.events.size()-1).equals("move:900:600");
   if(end==0){
    t.onTouchEvent(one(1,900,600));assert !GameActivity.mouse&&GameActivity.events.get(GameActivity.events.size()-1).equals("button:false:900:600");
    t.syncContext(0);t.syncToolToken(0);assert GameActivity.events.stream().noneMatch(s->escaped(s));
   }else{
    if(end==1){GameActivity.context=16;t.syncContext(16);}
    else if(end==2)t.onTouchEvent(two(5,1,900,600,1100,600));
    else t.setBlocked(true);
    assert !GameActivity.mouse&&GameActivity.events.stream().noneMatch(s->s.startsWith("key:27:"))&&GameActivity.events.contains("key:539:true"):"end "+end+" "+GameActivity.events;
   }
   Handler.advance(200);assert !GameActivity.mouse&&!GameActivity.keys[27]&&!GameActivity.keys[539];
  }
  GameActivity.context=512;GameActivity.tool=0;GameActivity.generation=78;TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(512);
  int pans=GameActivity.cameraCommands;t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert !GameActivity.mouse&&GameActivity.cameraCommands>pans:"tool 0 still pans";
  t.onTouchEvent(one(1,800,550));Handler.advance(200);GameActivity.tool=1;GameActivity.generation=1;clean();
 }
 /** The same report while the manager holds the mouse for a scroll bar of the catalog or for a held original button. */
 static TouchLayer edition(boolean stories,int mode,int kind,int tool){
  TouchLayer t=layer(mode,kind,tool);if(stories){t=new TouchLayer(new android.content.Context(),true);t.syncContext(mode);}
  t.syncToolToken(GameActivity.nativeTouchToolToken());
  Handler.advance(1000);GameActivity.events.clear();return t;
 }
 static final int RELEASE=150;
 static boolean sent(int key){return GameActivity.events.contains("key:"+key+":true");}
 /** Back while the port holds a mouse button: the button comes up, no key of Back in the same frame; the next Back works. */
 static void backEndsHeld(){
  for(boolean stories:new boolean[]{false,true}){
   String who=stories?" Stories":" Legacy";
   // A drag that begins on the panel of a build tool is reported as UI (5), but the game gives it to the tool.
   for(int tool:new int[]{3,4,6})for(int end=0;end<4;end++){
    if(tool!=3&&end!=0)continue;
    TouchLayer t=edition(stories,512,5,tool);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert GameActivity.mouse;GameActivity.events.clear();
    if(end==0)t.back();if(end==1)t.onTouchEvent(two(5,1,800,550,1000,650));if(end==2)t.onTouchEvent(one(3,800,550));if(end==3)t.releaseAll();
    int cancel=GameActivity.events.indexOf("key:539:true"),up=-1;for(int n=0;n<GameActivity.events.size();n++)if(GameActivity.events.get(n).startsWith("button:false"))up=n;
    assert !GameActivity.mouse&&cancel>=0&&cancel<up:"a drag from the panel still builds or keeps the mouse"+who+" "+end+" "+GameActivity.events;
    Handler.advance(400);assert !sent(27)&&!sent(72):"Back during a drag from the panel sends its own key"+who+" "+GameActivity.events;
    GameActivity.events.clear();t.back();Handler.advance(400);assert sent(stories?27:72):"the next Back"+who+" "+GameActivity.events;t.releaseAll();clean();
   }
   // Both Java mouse messages have finished, but a stalled engine may not have
   // consumed either. Cancellation must be queued before Back's first UI query.
   for(int tool:new int[]{3,4}){
    // Stories world points have a separate acknowledged native protocol. A
    // drawing-panel tap uses the ordinary mouse queue in both implementations.
    TouchLayer queued=edition(stories,512,5,tool);tap(queued,600,500);Handler.advance(200);
    assert !GameInput.mouseHeld():"ordinary tap release";GameActivity.events.clear();queued.back();
    assert GameActivity.events.get(0).equals("key:540:false")&&!sent(539):
      "withdraw only pending buttons before a blocking query"+who+" "+GameActivity.events;
    Handler.advance(400);queued.releaseAll();clean();
    queued=edition(stories,512,5,tool);tap(queued,600,500);Handler.advance(200);
    GameActivity.generation++;queued.syncToolToken(GameActivity.nativeTouchToolToken());
    GameActivity.events.clear();queued.back();
    assert !sent(539)&&!GameActivity.events.contains("key:540:false"):GameActivity.events;
    Handler.advance(400);queued.releaseAll();clean();
   }
   if(stories)for(int tool:new int[]{3,4})for(int cancel=0;cancel<3;cancel++){
    TouchLayer queued=edition(true,512,2,tool);
    int scans=GameActivity.targetQueries,points=GameActivity.csClicks,cancels=GameActivity.csCancels;
    tap(queued,600,500);Handler.advance(80);
    assert GameActivity.targetQueries==scans&&GameActivity.csClicks==points+1;
    GameActivity.drawingBusy=true;
    int[] saves={0};assert queued.deferDrawingSave(()->saves[0]++);
    queued.onTouchEvent(one(0,610,500));queued.finishDrawingSave();Handler.advance(32);
    assert saves[0]==0;
    if(cancel==0)queued.back();
    if(cancel==1)queued.onTouchEvent(two(5,1,610,500,700,600));
    if(cancel==2)queued.onTouchEvent(one(1,610,500));
    assert GameActivity.csClicks==points+1;
    assert (GameActivity.csCancels>cancels)==(cancel!=2);
    GameActivity.drawingBusy=false;Handler.advance(250);
    assert saves[0]==(cancel==0?0:1);
    assert GameActivity.csClicks==points+(cancel==2?2:1);
    GameActivity.csClicks=points;
    queued.releaseAll();clean();
   }
   // Scroll bars and sliders without a drawing tool, in every mode; a Sim that is turned.
   for(int[] c:new int[][]{{128,5,1},{256,5,1},{256,5,2},{512,5,1},{64,5,1},{4,5,0},{4,2,0},{2|128,5,0}}){
    TouchLayer t=edition(stories,c[0],c[1],c[2]);t.onTouchEvent(one(0,600,500));t.onTouchEvent(one(2,800,550));assert GameActivity.mouse:"no capture "+c[0];
    GameActivity.events.clear();t.back();assert !GameActivity.mouse:"Back leaves a button held"+who+" "+c[0];
    Handler.advance(400);assert GameActivity.events.stream().noneMatch(e->e.startsWith("key:")):"Back during a drag of the interface"+who+" "+c[0]+" "+GameActivity.events;
    t.onTouchEvent(one(1,800,550));GameActivity.events.clear();t.back();Handler.advance(400);assert GameActivity.events.stream().anyMatch(e->e.startsWith("key:")):"the next Back"+who+" "+c[0];t.releaseAll();clean();
   }
   // A tap that is still down ends first.
   TouchLayer t=edition(stories,128,1,1);tap(t,600,500);Handler.advance(60);assert GameActivity.mouse;GameActivity.events.clear();t.back();
   assert !GameActivity.mouse&&!sent(27):"Back in the frame of a tap's release"+who+" "+GameActivity.events;Handler.advance(RELEASE-1);assert !sent(27):GameActivity.events;
   t.syncContext(GameActivity.context=256);t.syncContext(GameActivity.context=128); // The game reports other modes meanwhile.
   Handler.advance(400);assert sent(27):"Back after a tap is lost"+who;t.releaseAll();clean();
   // The game reports no mode during the press, which ends the tap early: the same wait.
   if(stories){t=edition(stories,128,1,1);tap(t,600,500);Handler.advance(60);t.syncContext(GameActivity.context=0);assert !GameActivity.mouse;GameActivity.events.clear();t.back();
    assert !sent(27):"Back in the frame in which a tap was ended";t.syncContext(GameActivity.context=256);Handler.advance(400);assert sent(27);t.releaseAll();clean();}
   // A pen or a mouse draws with the tool; the Stories games report no mode meanwhile.
   for(int tool:new int[]{3,1}){
    TouchLayer pen=edition(stories,512,2,tool);pen.cancelStylus=()->{if(GameInput.mouseHeld())GameInput.nativeMouseButton(0,false);};
    GameInput.nativeMouseButton(0,true);if(stories){GameActivity.context=0;GameActivity.tool=0;pen.syncContext(0);pen.syncToolToken(0);}
    GameActivity.events.clear();pen.back();int cancel=GameActivity.events.indexOf("key:539:true"),up=-1;
    for(int n=0;n<GameActivity.events.size();n++)if(GameActivity.events.get(n).startsWith("button:false"))up=n;
    assert !GameInput.mouseHeld()&&up>=0&&(tool==3?cancel>=0&&cancel<up:cancel<0):"Back during a drag of a pen or mouse"+who+" "+GameActivity.events;
    Handler.advance(400);assert !sent(27)&&!sent(72):GameActivity.events;pen.releaseAll();clean();
   }
  }
 }
 static void castawayWidget(){
  for(int kind:new int[]{45,65537})for(int end=0;end<3;end++){
   GameActivity.context=256;GameActivity.kind=kind;GameActivity.tool=1;GameActivity.generation=79;GameActivity.mouse=false;
   TouchLayer t=new TouchLayer(new android.content.Context(),true);t.syncContext(256);t.syncToolToken(GameActivity.nativeTouchToolToken());
   GameActivity.events.clear();t.onTouchEvent(one(0,600,500));
   if(kind==45)t.onTouchEvent(one(2,700,500));else Handler.advance(700);
   assert GameActivity.mouse&&GameActivity.events.contains("button:true:600:500"):"kind "+kind+" "+GameActivity.events;
   GameActivity.context=0;GameActivity.tool=0;GameActivity.generation=0;
   for(int n=0;n<20;n++){t.syncContext(0);t.syncToolToken(0);Handler.advance(32);}
   assert GameActivity.mouse:"the own press on a widget must last, kind "+kind+" "+GameActivity.events;
   if(kind==45){t.onTouchEvent(one(2,900,500));assert GameActivity.events.get(GameActivity.events.size()-1).equals("move:900:500"):GameActivity.events;}
   int x=kind==45?900:600;
   if(end==0){t.onTouchEvent(one(1,x,500));assert GameActivity.events.get(GameActivity.events.size()-1).equals("button:false:"+x+":500"):GameActivity.events;}
   else if(end==1){GameActivity.context=16;t.syncContext(16);}
   else t.setBlocked(true);
   assert !GameActivity.mouse:"kind "+kind+" end "+end+" "+GameActivity.events;
   Handler.advance(200);assert !GameActivity.mouse&&!GameActivity.keys[27]&&!GameActivity.keys[539];
  }
  GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=1;GameActivity.generation=1;clean();
 }
 static boolean shown(GameActivity a){return a.buildButtons.visibility==0&&a.buildButtons.remove.visibility==0;}
 static void castawayCtrl(){
  GameActivity.castaway=true;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,true);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
  GameActivity.context=512;a.refreshObjectControls();assert shown(a):"Castaway has no build buttons in Build mode";
  GameActivity.buildTool=1;a.refreshObjectControls();a.buildButtons.area.performClick();assert GameActivity.keys[0x10]&&BuildButtons.latched():"whole room";
  GameActivity.buildTool=3;a.refreshObjectControls();assert !GameActivity.keys[0x10]&&a.buildButtons.area.visibility==0:"another tool gives Shift another meaning";
  a.buildButtons.area.performClick();assert GameActivity.keys[0x10];GameActivity.context=128;a.refreshObjectControls();assert !GameActivity.keys[0x10]:"Shift outside Build mode";
  GameActivity.context=512;GameActivity.buildTool=6;a.refreshObjectControls();assert a.buildButtons.remove.visibility==8&&a.buildButtons.area.visibility==8:"no button without an effect";
  GameActivity.buildTool=0;a.refreshObjectControls();assert a.buildButtons.area.visibility==8;
  a.buildButtons.remove.performClick();assert GameActivity.keys[0x11];
  GameInput.nativeMouseButton(0,true);GameActivity.context=0;for(int n=0;n<8;n++){Handler.advance(250);a.refreshObjectControls();}assert GameActivity.keys[0x11]:"a press must not drop Ctrl";
  GameInput.nativeMouseButton(0,false);GameActivity.context=512;Handler.advance(250);a.refreshObjectControls();assert GameActivity.keys[0x11]&&shown(a);
  for(int mode:new int[]{64,128,256,2|512,1,16}){GameActivity.context=mode;a.refreshObjectControls();assert !shown(a)&&!GameActivity.keys[0x11]:"mode "+mode;
   GameActivity.context=512;a.refreshObjectControls();a.buildButtons.remove.performClick();assert GameActivity.keys[0x11];}
  GameActivity.context=0;Handler.advance(600);a.refreshObjectControls();assert !shown(a)&&!GameActivity.keys[0x11]:"lot exit";
  GameActivity.context=512;a.refreshObjectControls();a.buildButtons.remove.performClick();a.settingsDialog=new android.app.AlertDialog();a.refreshObjectControls();assert !GameActivity.keys[0x11]:"dialog";a.settingsDialog=null;
  a.refreshObjectControls();a.buildButtons.remove.performClick();a.onPause();assert !GameActivity.keys[0x11]:"pause";
  a.refreshObjectControls();a.buildButtons.remove.performClick();a.onDestroy();assert !GameActivity.keys[0x11]:"exit";GameActivity.castaway=false;
 }
 static void townDecoration(){
  for(boolean castaway:new boolean[]{false,true}){
   GameActivity.castaway=castaway;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,castaway);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
   GameActivity.context=64;GameActivity.tool=0;GameActivity.kind=2;GameActivity.decoration=0;GameActivity.removals=0;GameActivity.removeHit=true;
   a.refreshObjectControls();assert !shown(a):"Remove without the decoration tool";
   // The idle Hand: a visible toggle that holds no key. A tap picks up as ever until it is latched.
   if(!GameInput.attached(null)){GameActivity.decoration=4|1;a.refreshObjectControls();assert !shown(a):"Pet and Life Stories";GameActivity.decoration=0;break;}
   GameActivity.decoration=4|1;a.refreshObjectControls();assert shown(a)&&a.buildButtons.area.visibility==8&&a.rotateLeftButton.visibility==8;
   tap(a.touch,600,500);clean();assert GameActivity.removals==0;
   a.buildButtons.remove.performClick();assert a.touch.removesDecorations()&&!GameActivity.keys[0x11]&&!BuildButtons.latched()&&GameActivity.removals==0;
   int picks=GameActivity.picks;
   int clicks=GameActivity.clicks;tap(a.touch,600,500);tap(a.touch,300,500);clean();assert GameActivity.removals==2&&GameActivity.clicks==clicks&&a.touch.removesDecorations():"one removal for each tap";
   assert GameActivity.picks==picks:"armed tap blocked on UI pick";
   int warnings=GameActivity.notices;
   GameActivity.removeHit=false;GameActivity.removalSlow=true;tap(a.touch,600,500);clean();
   assert GameActivity.removals==3&&GameActivity.clicks==clicks&&GameActivity.notices==warnings;
   tap(a.touch,600,500);clean();assert GameActivity.removals==3&&GameActivity.notices==++warnings:"busy retry";
   GameActivity.removalSlow=false;a.touch.pollCommands();a.touch.pollCommands();
   assert GameActivity.notices==++warnings:"silent or repeated rejection";GameActivity.removeHit=true;
   // A drag is the camera; a press on the panel and a tool that changed under the finger remove nothing.
   a.touch.onTouchEvent(one(0,600,500));a.touch.onTouchEvent(one(2,900,650));a.touch.onTouchEvent(one(1,900,650));clean();assert GameActivity.removals==3;
   GameActivity.kind=1;tap(a.touch,600,500);clean();GameActivity.kind=2;assert GameActivity.removals==3&&GameActivity.clicks==clicks+1;
   a.touch.onTouchEvent(one(0,600,500));GameActivity.decoration=8|1;a.touch.onTouchEvent(one(1,600,500));clean();
   assert GameActivity.removals==3&&GameActivity.notices==++warnings:"changed Hand";
   // Back ends the mode and sends no key; a catalog item, a dialog and another tool end it too.
   a.refreshObjectControls();assert a.touch.removesDecorations();GameActivity.events.clear();a.touch.back();assert !a.touch.removesDecorations()&&GameActivity.events.stream().noneMatch(s->s.startsWith("key:"));
   a.buildButtons.remove.performClick();GameActivity.decoration=12|2;GameActivity.tool=7;a.refreshObjectControls();assert !shown(a)&&!a.touch.removesDecorations()&&a.rotateLeftButton.visibility==0;
   GameActivity.decoration=16|1;GameActivity.tool=0;a.refreshObjectControls();a.buildButtons.remove.performClick();a.touch.setBlocked(true);a.refreshObjectControls();assert !a.touch.removesDecorations();a.touch.setBlocked(false);
   a.refreshObjectControls();a.buildButtons.remove.performClick();GameActivity.decoration=0;a.refreshObjectControls();assert shown(a)&&a.touch.removesDecorations():"a short gap";
   int c0=GameActivity.clicks,cs0=GameActivity.csClicks;
   tap(a.touch,600,500);clean();
   assert GameActivity.clicks-c0==(castaway?0:1)&&GameActivity.csClicks-cs0==(castaway?1:0)&&GameActivity.removals==3:"gap swallowed town click";
   Handler.advance(600);a.refreshObjectControls();assert !shown(a)&&!a.touch.removesDecorations();
   // In the hand: both turns, Remove acts on this one at once, Back is the cross.
   GameActivity.decoration=20|3;GameActivity.tool=7;a.refreshObjectControls();assert shown(a)&&a.objectControls.visibility==0&&a.rotateLeftButton.visibility==0;
   a.rotateLeftButton.performClick();assert GameActivity.keys[0xBE];clean();a.rotateButton.performClick();assert GameActivity.keys[0xBC];clean();
   GameActivity.events.clear();a.touch.back();assert GameActivity.events.contains("key:27:true");clean();
   warnings=GameActivity.notices;GameActivity.removalBusy=true;a.buildButtons.remove.performClick();
   assert GameActivity.notices==warnings+1&&GameActivity.removals==3;
   GameActivity.removalBusy=false;
   a.buildButtons.remove.performClick();assert GameActivity.removals==4&&GameActivity.decoration==(4|1)&&!a.touch.removesDecorations();
   // A lot held over the town has neither.
   GameActivity.decoration=0;Handler.advance(600);a.refreshObjectControls();assert !shown(a)&&a.objectControls.visibility==0&&a.rotateLeftButton.visibility==8;
  }
  GameActivity.castaway=false;GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=1;GameActivity.generation=1;GameActivity.csClicks=0;clean();
 }
 /** A decoration in the hand behaves as an object on a lot: a finger moves only the preview, the check mark puts one down, and the
  *  next copy of the catalog item needs a place of its own first. */
 static void townPlacement(){
  if(!GameInput.attached(null))return; // Pet and Life Stories have no decorations.
  for(boolean castaway:new boolean[]{false,true}){
   GameActivity.castaway=castaway;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,castaway);a.createObjectControls(new FrameLayout(a));a.firstFrame=true;
   GameActivity.context=64;GameActivity.kind=2;GameActivity.tool=7;GameActivity.decoration=4|2;GameActivity.csClicks=0;a.refreshObjectControls();
   String game=castaway?" Castaway":" Legacy";int clicks=GameActivity.clicks;
   assert a.objectControls.visibility==0&&!a.placeButton.enabled&&a.cancelButton.enabled:"the check mark before the preview has a place"+game;
   a.placeButton.performClick();clean();assert GameActivity.clicks==clicks;
   tap(a.touch,600,500);tap(a.touch,900,400);clean();a.refreshObjectControls();
   assert GameActivity.clicks==clicks&&GameActivity.csClicks==0:"a tap puts the decoration down"+game+" clicks="+(GameActivity.clicks-clicks);
   assert Math.round(GameActivity.x*2400)==900&&Math.round(GameActivity.y*1080)==400&&a.placeButton.enabled:"a tap does not move the preview"+game;
   GameActivity.events.clear();a.placeButton.performClick();clean();
   assert GameActivity.clicks==clicks+1&&GameActivity.events.contains("button:true:900:400"):"the check mark puts one down"+game+GameActivity.events;
   GameActivity.decoration=8|2;a.refreshObjectControls(); // The game takes the next copy into the hand at the same place.
   assert !a.placeButton.enabled&&a.cancelButton.enabled:"a second check mark puts a second one on the first"+game;
   a.placeButton.performClick();clean();assert GameActivity.clicks==clicks+1;
   GameActivity.events.clear();a.cancelButton.performClick();clean();assert GameActivity.events.contains("key:27:true")&&GameActivity.clicks==clicks+1:"the cross"+game;
   GameActivity.decoration=12|2;a.refreshObjectControls();
   a.touch.onTouchEvent(one(0,600,500));a.touch.onTouchEvent(one(2,900,650));a.touch.onTouchEvent(one(1,900,650));clean();a.refreshObjectControls();
   assert GameActivity.clicks==clicks+1&&a.placeButton.enabled:"a drag"+game;
   // The check mark clicks at the cursor: not on the panel, and not under a moved camera.
   GameActivity.kind=1;tap(a.touch,100,900);clean();GameActivity.kind=2;a.refreshObjectControls();assert GameActivity.clicks==clicks+2&&!a.placeButton.enabled:"the cursor is on the panel"+game;
   tap(a.touch,600,500);clean();a.refreshObjectControls();assert GameActivity.clicks==clicks+2&&a.placeButton.enabled;
   a.touch.onTouchEvent(one(0,600,500));a.touch.onTouchEvent(two(5,1,600,500,900,500));a.touch.onTouchEvent(two(2,0,650,520,950,520));
   a.touch.onTouchEvent(two(6,1,650,520,950,520));a.touch.onTouchEvent(one(1,650,520));clean();a.refreshObjectControls();
   assert GameActivity.clicks==clicks+2&&!a.placeButton.enabled:"the camera has moved"+game;
   // One that stood already: it can be put back where it is, and a tap moves it too.
   GameActivity.decoration=16|1;a.refreshObjectControls();GameActivity.decoration=16|3;a.refreshObjectControls();assert a.placeButton.enabled:"turned in place"+game;
   tap(a.touch,700,300);clean();a.refreshObjectControls();assert GameActivity.clicks==clicks+2&&a.placeButton.enabled:"a tap puts down the picked one"+game;
   GameActivity.kind=1;tap(a.touch,100,900);clean();GameActivity.kind=2;a.refreshObjectControls();assert GameActivity.clicks==clicks+3&&!a.placeButton.enabled;
   // A gamepad moves the cursor itself, so its button still puts down. So does a tap with a whole lot in the hand.
   GameActivity.decoration=20|2;a.refreshObjectControls();a.touch.controllerClick(.5f,.5f,false);clean();assert GameActivity.clicks==clicks+4:"gamepad"+game;
   GameActivity.decoration=0;Handler.advance(600);a.refreshObjectControls();assert a.placeButton.enabled:"a lot in the hand"+game;
   tap(a.touch,600,500);clean();assert GameActivity.clicks==clicks+5:"a lot in the hand"+game;
   if(!castaway){ // Removed, and the finger taps the same pixel for the one behind: the game must see a move first.
    GameActivity.tool=0;GameActivity.decoration=24|1;a.refreshObjectControls();tap(a.touch,600,500);clean();GameActivity.events.clear();tap(a.touch,600,500);clean();
    int press=GameActivity.events.indexOf("button:true:600:500");
    assert press>0&&GameActivity.events.subList(0,press).contains("warp"):"no mouse move before a tap on the same pixel "+GameActivity.events;
   }
  }
  GameActivity.castaway=false;GameActivity.decoration=0;GameActivity.context=512;GameActivity.kind=2;GameActivity.tool=1;GameActivity.generation=1;GameActivity.csClicks=0;clean();
 }
 static void cheatsButton(){
  for(boolean castaway:new boolean[]{false,true}){
   GameActivity.castaway=castaway;GameActivity a=new GameActivity();GameActivity.active=a;a.touch=new TouchLayer(a,castaway);a.showTouchSettings();
   android.widget.Button cheats=null;for(Object child:((LinearLayout)((ScrollView)a.settingsDialog.view).child).children)
    if(child instanceof android.widget.Button&&(((TextView)child).text.equals("Game cheats")||((TextView)child).text.equals("Читы игры")))cheats=(android.widget.Button)child;
   assert cheats!=null:"no Game cheats button in the port dialog, castaway="+castaway;
   int before=GameActivity.cheatRequests;cheats.performClick();assert a.settingsDialog==null&&GameActivity.cheatRequests==before:"the list refuses while the dialog is open";
   Handler.advance(1);assert GameActivity.cheatRequests==before+1;
  }
  GameActivity.castaway=false;
 }
 static void cameraSettings()throws Exception{
  for(boolean stories:new boolean[]{false,true})for(int stop=0;stop<15;stop++){
   TouchLayer previous=layer(128,2,1);previous.releaseAll();
   GamePreferences.cameraGain=150;GamePreferences.cameraCoast=80;
   TouchLayer t=new TouchLayer(new android.content.Context(),stories);t.syncContext(128);
   float startDx=GameActivity.cameraDx;
   t.onTouchEvent(one(0,600,500));Handler.advance(16);t.onTouchEvent(one(2,700,500));
   assert Math.abs(GameActivity.cameraDx-startDx-150f/2400)<.00001f:"shared saved camera gain";
   Handler.advance(16);t.onTouchEvent(one(2,800,500));t.onTouchEvent(one(1,800,500));
   int before=GameActivity.cameraCommands;Handler.advance(16);
   if(GameActivity.cameraCommands<=before){
    String detail="stories="+stories+" stop="+stop+" serial="+GameInput.inputSerial()+" context="+GameActivity.context;
    for(String name:new String[]{"cameraInputStamp","cameraToolStamp","originToken","pointer","stream","originContext","originEpoch"}){
     java.lang.reflect.Field f=TouchLayer.class.getDeclaredField(name);f.setAccessible(true);detail+=" "+name+"="+f.get(t);
    }
    detail+=" events="+GameActivity.events.subList(Math.max(0,GameActivity.events.size()-12),GameActivity.events.size());throw new AssertionError(detail);
   }
   if(stop==0)t.onTouchEvent(one(0,900,500));
   if(stop==1)t.setBlocked(true);if(stop==2)GameActivity.layoutEpoch++;
   if(stop==3)GameActivity.generation++;if(stop==4)GameActivity.nativePause(true);
   if(stop==5)GameInput.nativeKey(0x50,true);if(stop==6)t.releaseLocal();
   if(stop==7)t.onSizeChanged(2400,1080,2400,1080);
   if(stop==8)GameInput.nativeTouchToolMenu(0,128,GameActivity.gameSize,GameActivity.layoutEpoch);
   if(stop==9)GameInput.nativeMouseWarp(.5f,.5f);if(stop==10)GameInput.nativeMouseWheel(120);
   if(stop==11)GameInput.nativeTouchObjectPreview(GameActivity.nativeTouchToolToken());
   if(stop==12){java.lang.reflect.Field field=GameInput.class.getDeclaredField("backend");field.setAccessible(true);GameInput.Backend owner=(GameInput.Backend)field.get(null);GameInput.Backend next=(GameInput.Backend)java.lang.reflect.Proxy.newProxyInstance(GameInput.Backend.class.getClassLoader(),new Class[]{GameInput.Backend.class},(a,b,c)->null);GameInput.attach(next);GameInput.detach(next);GameInput.attach(owner);}
   if(stop==13){GameActivity a=new GameActivity();a.started=true;GameInput.nativeKey(0x11,true);GameInput.nativeKey(0x11,false);}
   if(stop==14){
    java.lang.reflect.Field field=GameInput.class.getDeclaredField("backend");field.setAccessible(true);GameInput.Backend owner=(GameInput.Backend)field.get(null);
    GameInput.Backend next=(GameInput.Backend)java.lang.reflect.Proxy.newProxyInstance(GameInput.Backend.class.getClassLoader(),new Class[]{GameInput.Backend.class},(a,b,c)->{throw new AssertionError("old coast queried replacement backend");});
    GameInput.attach(next);java.lang.reflect.Field tick=TouchLayer.class.getDeclaredField("cameraTick");tick.setAccessible(true);((Runnable)tick.get(t)).run();GameInput.attach(owner);
   }
   before=GameActivity.cameraCommands;Handler.advance(48);assert GameActivity.cameraCommands==before:"camera inertia cancellation "+stop;
   t.releaseAll();GameInput.nativeKey(0x50,false);GameActivity.paused=false;noExtra(t);
  }
  for(boolean stories:new boolean[]{false,true}){
   TouchLayer previous=layer(128,2,1);previous.releaseAll();
   TouchLayer t=new TouchLayer(new android.content.Context(),stories);t.syncContext(128);
   t.onTouchEvent(one(0,700,500));t.onTouchEvent(two(5,1,700,500,1100,500));
   Handler.advance(16);t.onTouchEvent(two(2,0,650,480,1200,550));
   Handler.advance(16);t.onTouchEvent(two(2,0,600,460,1300,600));
   t.onTouchEvent(two(6,1,600,460,1300,600));t.onTouchEvent(one(1,600,460));
   int before=GameActivity.cameraCommands;float turn=GameActivity.cameraTurn,zoom=GameActivity.cameraZoom;
   Handler.advance(16);assert GameActivity.cameraCommands>before&&GameActivity.cameraTurn!=turn&&GameActivity.cameraZoom!=zoom:"pinch and twist inertia";
   t.onTouchEvent(one(0,800,500));before=GameActivity.cameraCommands;Handler.advance(48);assert GameActivity.cameraCommands==before;
   noExtra(t);
  }
  GamePreferences.cameraGain=100;GamePreferences.cameraCoast=0;
 }
 
 static void review(){
  for(int n=0;n<11;n++){
   TouchLayer t=edition(true,512,2,3);
   int points=GameActivity.csClicks, buttons=GameActivity.clicks;
   tap(t,600,500);Handler.advance(80);
   assert GameActivity.csClicks==points+1;
   GameActivity.drawingBusy=true;
   int[] saves={0,0};
   if(n==1)t.controllerClick(.35f,.4f,true);
   else {
    assert t.deferDrawingSave(()->saves[0]++);
    t.onTouchEvent(one(0,630,510));t.finishDrawingSave();
    t.onTouchEvent(one(1,630,510));t.finishDrawingSave();
    if(n==2){
     assert t.deferDrawingSave(()->saves[1]++);
     t.onTouchEvent(one(0,700,400));t.finishDrawingSave();
     t.onTouchEvent(one(1,700,400));t.finishDrawingSave();
    }
   }
   assert t.fingerOwnsCursor();
   Handler.advance(n==7?4000:n==10?15100:32);
   if(n==10)assert !t.fingerOwnsCursor()&&!t.drawingBusy();
   if(n==8)GameActivity.layoutEpoch++;
   long oldSize=GameActivity.gameSize;
   if(n==9)GameActivity.gameSize++;
   GameActivity.events.clear();
   if(n==0){GameActivity.tool=5;GameActivity.generation++;t.syncToolToken(GameActivity.nativeTouchToolToken());}
   if(n==3){GameActivity.kind=1;GameActivity.layoutEpoch++;GameActivity.context=2;t.syncContext(2);}
   if(n==4)t.setBlocked(true);
   if(n==5)GameInput.nativeMouseMove(.8f,.3f,false);
   GameActivity.drawingBusy=false;Handler.advance(350);
   GameActivity.gameSize=oldSize;
   int accepted=n==2?2:n==6||n==7?1:0;
   assert GameActivity.csClicks==points+1+accepted&&GameActivity.clicks==buttons:"case "+n+" "+GameActivity.events;
   assert saves[0]==Math.min(1,accepted)&&saves[1]==(n==2?1:0):"case "+n+" "+java.util.Arrays.toString(saves);
   t.releaseAll();clean();
  }
  for(int n=0;n<3;n++){
   TouchLayer t=edition(false,512,5,3);
   tap(t,600,500);Handler.advance(160);GameActivity.events.clear();
   if(n==0)t.onTouchEvent(one(3,600,500));else if(n==1)t.setBlocked(true);else t.back();
   assert GameActivity.events.get(0).equals("key:540:false"):GameActivity.events;
   t.releaseAll();clean();
  }
 }
public static void main(String[] args)throws Exception {heightPickup();heightButtons();cafGestures();castawayPoints();catalogInfoParity();catalogSelectionHandoff();touchUx();world();targetMenu();navigationMouseMoves();cameraContacts();pieDismiss();directTools();ui();multi();contextHold();widgetSwipes();cancelTap();settingsChord();floorGestures();gestureSafety();actualActivity();radialMenu();controller();objectPreview();objectRotation();catalogDrag();areaFill();commandHandoff();platform();cheatsButton();cameraSettings();review();System.out.println("Native-first touch PASS: guarded objectpreview/buttons/commit-once, kind6click-only, camera/tap2 distinction, mixed HUD/world pinches, pie off-item dismissal and slow item taps, held original buttons, remaining finger/rejoined pinch, UI hold right click and balanced cancellation, natural yaw, Escape order, pinned UI, Town0, Base/CS CAF native drag/pan/3xzoom, batched motion, chooser swipes, three-finger floors, no gesture clicks, full text/scale, held-object twist/fill serial, Activity ownership, safe insets/rotation, QA profile validation and display rates");}
}
'''

def method(source,signature):
    start=source.index(signature);opening=source.index('{',start);depth=1;end=opening+1
    while depth:
        depth+=(source[end]=='{')-(source[end]=='}');end+=1
    return source[start:end].replace('private ','')

def native_caf_checks(touch_source,cc):
    """Optional C fixture: TOUCH_CAF_CC='zig cc' python tools/check_touch.py."""
    import shlex,zig_build
    layout=(ROOT/'android/host/sims2_cas_layout.c').read_text(encoding='utf-8')
    getter=method(layout,'uint32_t s2_cas_view_editor(').replace('s2_cas_view_editor(', 'fixture_view_editor(',1)
    picker=method(touch_source,'static void cs_touch_barrier(')
    decoration=method(picker,'if ((result & 3) != 2 && !modal')
    source=r'''
#include <stdint.h>
#include <stddef.h>
#include <assert.h>
#include <stdio.h>
enum { M=0x10000,R=0x20000,E=0x30000,O=0x40000,RES=0x50000,W=0x60000,H=0x70000,N=0x70100 };
enum { S2_TOUCH_CAS=4,S2_TOUCH_FOCUSED_TEXT=1024 };
static uint32_t memory[0x02000000/4], flags;
#define MEM32(x) memory[(uint32_t)(x)/4]
static int void_vm_readable(uint32_t p,size_t n){return p && (uint64_t)p+n<=sizeof memory;}
static uint32_t void_thread_id(void){return 7;}
static unsigned s2_touch_context(void){return flags;}
static uint32_t cs_manager_root(uint32_t m){return MEM32(m+0x40);}
static struct {uint32_t manager,root,thread,modal;} cs_touch={M,R,7,0};
typedef struct {uint32_t editor,resource,manager,root;} cas_state;
static cas_state cas_states[2];
''' + getter + r'''
static uint32_t (*s2_cas_view_editor)(int)=fixture_view_editor;
''' + method(touch_source,'static int cs_cas_mode(') + '\n' + method(touch_source,'static uint32_t cs_caf_editor(') + '\n' + method(touch_source,'static int cs_caf_rotation_window(') + r'''
static int menu_extra;
static int menu_kind(uint32_t w,uint32_t m,uint32_t r){return menu_extra;}
static int (*s2_cs_menu_kind)(uint32_t,uint32_t,uint32_t)=menu_kind;
static int cs_pick_ready(uint32_t m,uint32_t r){return 1;}
static unsigned s2_touch_layout_epoch(void){return 1;}
static int decorate(int result,int extra){
    uint32_t modal=0,manager=M,root=R,hit=W;unsigned epoch=1;
    int controls=extra,speed=1;menu_extra=extra;
''' + decoration + r'''
    return result;
}
int main(void){
    cas_states[1]=(cas_state){E,RES,M,R};
    MEM32(0x014440EC)=O;MEM32(O)=0x011ACC80;MEM32(O+0x3C)=1;
    MEM32(M+0x40)=R;MEM32(E)=0x011B3540;MEM32(E+4)=M;
    MEM32(E+0xD8)=1;MEM32(E+0x2B4)=RES;MEM32(E+0x58)=R;
    MEM32(E+0x29C)=1;MEM32(R+0xD8)=1;MEM32(R+0x2C)=800;
    assert(cs_caf_editor()==E); /* 4:3 identity does not require widened panes. */
    MEM32(M+0x30)=W;assert(cs_caf_editor()==E);MEM32(M+0x30)=0; /* keep context during native capture */
    cs_touch.thread=8;assert(!cs_caf_editor());cs_touch.thread=7;
    cs_touch.modal=W;assert(!cs_caf_editor());cs_touch.modal=0;
    flags=16;assert(!cs_caf_editor());flags=S2_TOUCH_FOCUSED_TEXT;assert(cs_caf_editor()==E);flags=0;
    MEM32(O+0x3C)=8;assert(!cs_caf_editor());MEM32(O+0x3C)=1;
    s2_cas_view_editor=0;assert(!cs_caf_editor());s2_cas_view_editor=fixture_view_editor;
    const unsigned offsets[]={0,4,0xD8,0x2B4,0x58,0x29C};
    for(unsigned i=0;i<sizeof offsets/sizeof offsets[0];i++){
        uint32_t saved=MEM32(E+offsets[i]);MEM32(E+offsets[i])=0;assert(!cs_caf_editor());MEM32(E+offsets[i])=saved;
    }
    MEM32(E+0x5B0)=1;assert(!cs_caf_editor());MEM32(E+0x5B0)=0;
    MEM32(R+0xD8)=0;assert(!cs_caf_editor());MEM32(R+0xD8)=1;
    MEM32(M+0x40)=R+4;assert(!cs_caf_editor());MEM32(M+0x40)=R;
    MEM32(M+0x38)=W;assert(!cs_caf_editor());MEM32(M+0x38)=0;
    MEM32(M+0x17C)=1;assert(!cs_caf_editor());MEM32(M+0x17C)=0;
    MEM32(W+4)=M;MEM32(W+0x10)=0x4D097B6D;MEM32(W+0x98)=H;
    MEM32(H)=N;MEM32(H+4)=N;MEM32(N)=H;MEM32(N+4)=H;MEM32(N+8)=E+0x164;
    MEM32(E+0x164)=0x011B37F4;assert(cs_caf_rotation_window(W,E));
    MEM32(N+8)=E;assert(!cs_caf_rotation_window(W,E));MEM32(N+8)=E+0x164;
    MEM32(E+0x164)=0;assert(!cs_caf_rotation_window(W,E));MEM32(E+0x164)=0x011B37F4;
    MEM32(N+4)=N;assert(!cs_caf_rotation_window(W,E));MEM32(N+4)=H;
    MEM32(N)=N;assert(!cs_caf_rotation_window(W,E));MEM32(N)=H;
    MEM32(H+4)=H;assert(!cs_caf_rotation_window(W,E));MEM32(H+4)=N;
    MEM32(W+0x98)=0xFFFFFFF0;assert(!cs_caf_rotation_window(W,E));MEM32(W+0x98)=H;
    MEM32(W+0x10)=0xE000;assert(!cs_caf_rotation_window(W,E));MEM32(W+0x10)=0x4D097B6D;
    MEM32(W+4)=M+4;assert(!cs_caf_rotation_window(W,E));MEM32(W+4)=M;
    for(unsigned count=64;count<=65;count++){
        MEM32(H)=N;MEM32(H+4)=N+(count-1)*32;
        for(unsigned i=0;i<count;i++){
            uint32_t node=N+i*32;
            MEM32(node)=i+1==count?H:node+32;MEM32(node+4)=i?node-32:H;
            MEM32(node+8)=i?0:E+0x164;
        }
        assert(cs_caf_rotation_window(W,E)==(count==64));
    }
    for(int extra=0;extra<4096;extra++)assert(decorate(2,extra)==2);
    assert(decorate(1,0)==1&&decorate(0,0)==0&&decorate(0,256)==257);
    puts("Native CAF owner/capture/lifetime, bounded procedure ring and scene/UI kind checks PASS");
    return 0;
}
'''
    out=Path(os.environ.get('S2_CHECK_TMP', str(ROOT/'build')))/'test-touch-caf';out.mkdir(parents=True,exist_ok=True)
    path=out/'check.c';path.write_text(source,encoding='utf-8',newline='\n')
    binary=out/('check.exe' if os.name=='nt' else 'check')
    env=os.environ.copy();env['ZIG_GLOBAL_CACHE_DIR']=str(out/'zig-global-cache');env['ZIG_LOCAL_CACHE_DIR']=str(out/'zig-local-cache')
    zig_build.run([*shlex.split(cc),'-std=c11','-O0',str(path),'-o',str(binary)],env=env,check=True)
    subprocess.run([str(binary)],check=True)

STORIES_CTRL=r'''package org.sims2.port;
import android.graphics.Color;import android.os.Handler;import android.view.*;import android.widget.*;
/** The actual Ctrl button, tick, focus and pause code of StoriesControls over the real TouchLayer. */
public class StoriesCtrlCheck {
 static class Owner extends android.content.Context {boolean hasWindowFocus(){return true;}}
 static class Part {void close(){}void dismiss(){}void cancel(){}void stop(){}void release(){}void setEnabledInput(boolean b){}}
 final Owner activity=new Owner();final Part gamepad=new Part(),desktop=new Part(),cameraDrag=new Part(),popup=new Part();
 Part cheats,textEditor,fps;boolean running=true,dialog,closed;CheckBox testingCheats;BuildButtons buildButtons;
 final FrameLayout root=new FrameLayout(activity);final TouchLayer touch=new TouchLayer(activity,true);
 final Handler handler=new Handler(android.os.Looper.getMainLooper());
 static int nativeTouchContext(){return GameActivity.context;}static long nativeTouchToolToken(){return GameActivity.nativeTouchToolToken();}
 static boolean nativeTestingCheats(){return false;}void updateFps(){}
 static class Hud {void refresh(){}Button button(int label,String icon){Button b=new Button(new Owner());b.setText(icon);return b;}}final Hud hud=new Hud();boolean attached(){return true;}
 static class Edition {String id="petstories";String distribution(){return id;}}final Edition launch=new Edition();
 private final Button toolsButton;private FrameLayout toolWheel;private int toolContext;private long toolSize,toolEpoch;
 static long nativeTouchGameSize(){return GameActivity.gameSize;}static long nativeTouchLayoutEpoch(){return GameActivity.layoutEpoch;}
 static boolean floorUsed;static int notices;static boolean nativeTouchFloorButtonUsed(){return floorUsed;}
 void touchNotice(String message){notices++;}String text(int id,Object...a){return R.values[id];}
 static class StoriesInput {static int requests,action=-1;static boolean nativeTouchToolMenu(int a,int c,long s,long e){assert c==GameActivity.context&&s==GameActivity.gameSize&&e==GameActivity.layoutEpoch;requests++;action=a;return true;}}
/* PRODUCTION */
 void mode(int context){GameActivity.context=context;Handler.advance(32);}
 boolean shown(){return buildButtons.visibility==View.VISIBLE&&buildButtons.remove.visibility==View.VISIBLE;}
 static boolean down(){return GameActivity.keys[0x11];}
 void latch(){mode(512);assert shown()&&!BuildButtons.latched();buildButtons.remove.performClick();assert BuildButtons.latched()&&down();}
 public static void main(String[] args){
  StoriesCtrlCheck s=new StoriesCtrlCheck();s.handler.post(s.tick);
  for(int mode:new int[]{0,64,128,256,1,2,4,16,512|1,512|2,512|1024}){s.mode(mode);assert !s.shown():"Ctrl outside Build mode "+mode;}
  s.latch();s.buildButtons.remove.performClick();assert !down()&&s.shown();
  for(int mode:new int[]{64,128,256,2,4,16,512|1,512|1024}){s.latch();s.mode(mode);assert !s.shown()&&!down():"Ctrl kept in mode "+mode;}
  s.latch();GameInput.nativeMouseButton(0,true);s.mode(0);Handler.advance(3000);assert s.shown()&&down():"a press must not drop Ctrl";
  GameInput.nativeMouseButton(0,false);Handler.advance(200);assert down();s.mode(512);assert s.shown()&&down();
  GameInput.nativeMouseButton(0,true);s.mode(0);GameInput.nativeMouseButton(0,false);s.mode(128);assert !s.shown()&&!down():"Live button";
  s.latch();s.mode(0);Handler.advance(600);assert !s.shown()&&!down():"lot exit";
  s.latch();s.dialog=true;Handler.advance(32);assert !s.shown()&&!down():"dialog";s.dialog=false;
  s.latch();s.focus(false);assert !down():"focus loss";s.focus(true);
  GameActivity.buildTool=1;s.latch();s.buildButtons.area.performClick();assert GameActivity.keys[0x10];
  GameActivity.buildTool=2;GameActivity.buildIdentity++;s.mode(512);assert !down()&&!GameActivity.keys[0x10]:"Stories Floor -> Wallpaper";
  s.latch();s.buildButtons.area.performClick();GameActivity.buildIdentity++;s.mode(512);assert !down()&&!GameActivity.keys[0x10]:"Stories same-mode tool change";
  s.mode(512);assert s.toolsButton.visibility==8;GamePreferences.showGameTools(true);
  for(int mode:new int[]{64,128,512|1,512|2,512|1024}){s.mode(mode);assert s.toolsButton.visibility==8:"tools in mode "+mode;}
  s.latch();s.toolsButton.performClick();assert s.toolWheel!=null&&s.toolWheel.children.size()==9&&!down():"no 45 degree tool, keys released";
  s.mode(512);assert s.toolsButton.visibility==8&&!s.shown()&&s.toolWheel!=null;
  ((Button)s.toolWheel.children.get(5)).performClick();assert s.toolWheel==null&&!s.dialog&&StoriesInput.requests==1&&StoriesInput.action==6:"top view after the omitted tool";
  s.launch.id="lifestories";s.mode(256);s.toolsButton.performClick();assert s.toolWheel.children.size()==8;
  ((Button)s.toolWheel.children.get(3)).performClick();assert StoriesInput.requests==2&&StoriesInput.action==4:"Life Stories has no sledgehammer";
  int before=notices;s.showToolWheel();FrameLayout stale=s.toolWheel;GameActivity.layoutEpoch++;((Button)stale.children.get(0)).performClick();
  assert s.toolWheel==null&&StoriesInput.requests==2&&notices==before+1:"stale layout";
  s.showToolWheel();s.mode(128);assert s.toolWheel==null&&!s.dialog:"mode change closes the wheel";
  s.mode(512);s.showToolWheel();s.back();assert s.toolWheel==null&&StoriesInput.requests==2:"Back closes the wheel";
  before=notices;floorUsed=true;s.mode(64);assert notices==before;s.mode(128);s.mode(256);assert notices==before+1&&GamePreferences.floorHintShown():"one floor hint";
  s.mode(512);s.showToolWheel();s.pause();assert s.toolWheel==null&&!s.running:"pause closes the wheel";s.running=true;s.handler.post(s.tick);
  GamePreferences.showGameTools(false);s.mode(512);
  s.latch();s.pause();assert !down()&&!s.running:"pause and exit";
  System.out.println("PASS Pet/Life Stories Ctrl button: Build mode only, lasts through a press, released on mode change, lot exit, dialog, focus loss and pause");
 }
}'''


def main():
    touch_source=(ROOT/'android/host/sims2_touch.c').read_text(encoding='utf-8')
    if os.environ.get('TOUCH_CAF_CC'): native_caf_checks(touch_source,os.environ['TOUCH_CAF_CC'])
    cs_picker=method(touch_source,'static void cs_touch_barrier(')
    menu_guard=cs_picker[:cs_picker.index('int extra = s2_cs_menu_kind')].rsplit('if (',1)[1]
    assert '(result & 3) != 2' in menu_guard, 'CAF scene kind 2 must bypass menu decoration: UI bit 1 would turn it into kind 3'
    assert 'int keep_raw_want = touch_live_want_fear_point(root, x, y);' in touch_source
    assert 'uint32_t target = keep_raw_want ? 0 :' in touch_source
    assert 's2_touch_context() != S2_TOUCH_LIVE' in touch_source
    assert 's2_ui_mouse_pick(root, x, y)' in touch_source
    assert '0x480E8304u' in touch_source
    assert 'if (!keep_raw_want && (result & 3) == 1)' in touch_source
    touch=(ROOT/'android/app/src/org/sims2/port/TouchLayer.java').read_text(encoding='utf-8')
    for required in ['[touch-drop] reason=', 'blocked="+blocked', 'retired="+retired',
                     'cmd="+commandSerial', 'kind="+originKind', 'ctx="+Integer.toHexString(context)',
                     'now-last<5000', 'lastDropByReason.put(reason,now)', 'touchBlockJustified()', 'stale block cleared',
                     'command "+commandSerial+" timed out', 'uptimeMillis()-commandStartedAt>15000',
                     'logTouchDrop("kind0")']:
        assert required in touch,required
    activity=(ROOT/'android/app/src/org/sims2/port/GameActivity.java').read_text(encoding='utf-8')
    assert 'boolean touchBlockJustified()' in activity
    assert 'targetMenu!=null||active!=this||!started' in activity
    assert 'focus="+(activity!=null&&activity.hasWindowFocus())' in activity
    assert 'overlay="+(activity!=null&&activity.inputOverlayOpen())' in activity
    for obsolete in ['touchPanel','addTouchControls','profileButton','HorizontalScrollView','nativeText(','loadControls(','int hudScale','float hudScale']:
        assert obsolete not in activity,obsolete
    assert 'root.addView(surface' in activity and 'root.addView(touch' in activity
    assert 'touch.pollCommands();' in activity, 'command polls reuse the existing Activity context timer'
    native=NATIVE
    for signature in ['static final class WorldTarget','static void touchObjectControlsChanged(','private Button objectButton(',
                      'private void createObjectControls(','private android.graphics.drawable.GradientDrawable objectControlBackground(','private TextView targetRadiusText(','private void positionTargetRadiusControls(','private void releaseBuildButtons(','private void refreshObjectControls(','private void stopHeightRepeat(','private void bindHeightButton(',
                      'private boolean canUsePhotoControls(','private void photoKey(',
                      'private boolean toolMenuValid(','private void closeToolMenu(','private void showToolMenu(',
                      'private void applySafeInsets(','static String userdataName(','static String displayRates(',
                      'private boolean ownsInput(','private void submitScale(','private void controlOption(','private void showTouchSettings(','private void showTimeHint(','private void showFloorHint(',
                      'private void showTextEditor(','private void handleTextReceipt(','private void cancelTextSession(',
                      'public void onWindowFocusChanged(','public void onBackPressed(','public void surfaceCreated(',
                      'public void surfaceDestroyed(','protected void onPause(','protected void onResume(','protected void onDestroy(']:
        native+=method(activity,signature)+'\n'
    for signature in ['private void closeTargetMenu(', 'private boolean inputOverlayOpen(',
                      'boolean touchBlockJustified(', 'static void logTouchDrop(']:
        native+=method(activity,signature)+'\n'
    native+=method(activity,'static void chooseWorldTarget(').replace('chooseWorldTarget(', 'actualChooseWorldTarget(')+'\n'
    STUBS['org/sims2/port/WorldTargetMenu.java']='''package org.sims2.port;
import android.content.Context;import android.graphics.Rect;import android.widget.FrameLayout;
import java.util.function.BooleanSupplier;import java.util.function.BiConsumer;
final class WorldTargetMenu extends FrameLayout {
 private final BooleanSupplier current;
 private final BiConsumer<WorldTargetMenu,GameActivity.WorldTarget> select;
 WorldTargetMenu(Context c,int width,int height,Rect area,long size,GameActivity.WorldTarget[] targets,BooleanSupplier current,
                 BiConsumer<WorldTargetMenu,GameActivity.WorldTarget> select){super(c);this.select=select;this.current=current;}
 boolean isCurrent(){return current.getAsBoolean();}
 void pick(GameActivity.WorldTarget target){select.accept(this,target);}
}
'''
    start=activity.index('if (active != null && active != this)');end=activity.index('active = this;',start)+len('active = this;')
    native+='void claim(){'+activity[start:end]+'}\n}\n'
    STUBS['org/sims2/port/GamepadLayer.java']='package org.sims2.port;class GamepadLayer{void release(){}void setEnabledInput(boolean b){}'+method((ROOT/'android/app/src/org/sims2/port/GamepadLayer.java').read_text(), 'static float normalize(')+'}'
    STUBS['android/hardware/input/InputManager.java']='package android.hardware.input;public class InputManager{public void unregisterInputDeviceListener(Object o){}}'
    STUBS['org/sims2/port/launcher/PortOptions.java']='package org.sims2.port.launcher;public class PortOptions{public static void append(android.content.Context c,android.widget.LinearLayout l,Object launch,String summary){}}'
    STUBS['android/view/View.java']=STUBS['android/view/View.java'].replace('public void setEnabled(', 'public int getVisibility(){return visibility;}public Object parent;public Object getParent(){return parent;}public int getLeft(){return 0;}public int getTop(){return 0;}private boolean selected;public void setSelected(boolean b){selected=b;}public boolean isSelected(){return selected;}public Object getBackground(){return background;}public android.content.res.Resources getResources(){return context.getResources();}public boolean pressed;public void setPressed(boolean value){pressed=value;}public interface Touch{boolean touch(View v,android.view.MotionEvent e);}public Touch touchListener;public void setOnTouchListener(Touch listener){touchListener=listener;}public void setEnabled(')
    STUBS['android/text/format/Formatter.java']='package android.text.format;public class Formatter{public static String formatFileSize(android.content.Context c,long n){return Long.toString(n);}}'
    native=native.replace(' LinearLayout heightControls;', ' Object neighborhoodSession;static boolean nativeNeighborhoodActive(boolean interaction){return true;}android.content.Context strings=this;static class NeighborhoodBackup{static class Manifest{long bytes,time;}}java.util.List<NeighborhoodBackup.Manifest> neighborhoodGenerations=java.util.Collections.emptyList();static boolean castaway;boolean isCastaway(){return castaway;}BuildButtons buildButtons; LinearLayout heightControls;')
    # Filesystem hygiene and package reporting are outside this touch fixture.
    STUBS['org/sims2/port/GalleryHygiene.java']='package org.sims2.port;final class GalleryHygiene{static void run(android.content.Context c,java.io.File profile){}}'
    STUBS['org/sims2/port/DamagedPackageNotice.java']='package org.sims2.port;final class DamagedPackageNotice{void close(){}}'
    sources={**STUBS,'org/sims2/port/GameActivity.java':native,'org/sims2/port/TouchCheck.java':CHECK}
    sources['org/sims2/port/SafeInsets.java']=(ROOT/'android/app/src/org/sims2/port/SafeInsets.java').read_text(encoding='utf-8')
    sources['org/sims2/port/BuildButtons.java']=(ROOT/'android/app/src/org/sims2/port/BuildButtons.java').read_text(encoding='utf-8').replace('private final Button remove,area;','final Button remove,area;')
    sources['org/sims2/port/FieldEditor.java']=(ROOT/'android/app/src/org/sims2/port/FieldEditor.java').read_text(encoding='utf-8')
    sources['org/sims2/port/GameInput.java']=(ROOT/'android/app/src/org/sims2/port/GameInput.java').read_text(encoding='utf-8')
    sources['org/sims2/port/TouchControlSettings.java']=(ROOT/'android/app/src/org/sims2/port/TouchControlSettings.java').read_text(encoding='utf-8')
    sources['org/sims2/port/EditionTouchCheck.java']='''package org.sims2.port;
public class EditionTouchCheck {private static int backMark=-1;public static void main(String[] args)throws Throwable {
 final int[] calls={0},backs={0};
 GameInput.Backend recording=(GameInput.Backend)java.lang.reflect.Proxy.newProxyInstance(GameInput.class.getClassLoader(),new Class[]{GameInput.Backend.class},(proxy,method,values)->{
  calls[0]++;
  if(method.getName().equals("nativeKey")&&(int)values[0]==0x11B){ // GameInput.backEscape: a mark for the Escape that follows, not a key
   assert (boolean)values[1];backs[0]++;backMark=GameActivity.events.size();return null;
  }
  if(method.getName().equals("nativeKey")&&backMark>=0){assert (int)values[0]==27&&(boolean)values[1]&&backMark==GameActivity.events.size();backMark=-1;}
  java.lang.reflect.Method target=GameActivity.class.getDeclaredMethod(method.getName(),method.getParameterTypes());target.setAccessible(true);
  try{return target.invoke(null,values);}catch(java.lang.reflect.InvocationTargetException e){throw e.getCause();}
 });
 GameInput.attach(recording);TouchCheck.main(new String[0]);assert calls[0]>100&&backMark==-1;
 // The Stories run the touch layer in its Castaway mode: there Back marks the Escape it sends.
 android.os.Handler.advance(1000);GameActivity.kind=GameActivity.context=128;GameActivity.pickX=GameActivity.pickY=-1;
 TouchLayer stories=new TouchLayer(new android.content.Context(),true);stories.syncContext(128);int before=backs[0];
 GameActivity.events.clear();stories.back();android.os.Handler.advance(200);
 assert backs[0]==before+1&&backMark==-1&&GameActivity.events.toString().equals("[pick, key:27:true, key:27:false]"):backs[0]+" "+GameActivity.events;GameInput.detach(recording);
 System.out.println("PASS shared owner bridge gestures: "+args[0]+" calls="+calls[0]);
}}'''
    sources['org/sims2/port/GameActivity.java']=sources['org/sims2/port/GameActivity.java'].replace('public class GameActivity extends ActivityBase {','public class GameActivity extends ActivityBase {static long nativeTouchCursor(){return 0;}')
    sources['org/sims2/port/GamePreferences.java']=sources['org/sims2/port/GamePreferences.java'].replace('class GamePreferences {','class GamePreferences {static final String LIFESTORIES="lifestories";static int cameraGain=100,cameraCoast;static int cameraSensitivity(){return cameraGain;}static boolean cameraSensitivity(int v){cameraGain=v;return true;}static int cameraInertia(){return cameraCoast;}static boolean cameraInertia(int v){cameraCoast=v;return true;}static int scale;static int uiScaleChoice(){return scale;}static boolean uiScaleChoice(int value){scale=value;return true;}static boolean verboseLogging(){return false;}static boolean verboseLogging(boolean value){return true;}static boolean singleCore(){return false;}static boolean singleCore(boolean value){return true;}')
    # Select the UI-scale control by its range: the shared panel also has a radius slider.
    scale_helper='''static SeekBar settingsScale(GameActivity a){
      LinearLayout content=(LinearLayout)((ScrollView)a.settingsDialog.view).child;
      for(Object child:content.children)if(child instanceof SeekBar&&((SeekBar)child).max==200)return (SeekBar)child;
      throw new AssertionError("UI scale slider missing");
    }
    '''
    part_start=CHECK.index('static void actualActivity(){')
    part_end=CHECK.index('static void ',part_start+10)
    sources['org/sims2/port/TouchCheck.java']=CHECK[:part_start]+scale_helper+CHECK[part_start:part_end].replace('SeekBar.latest','settingsScale(a)')+CHECK[part_end:]
    controls=(ROOT/'android/app/src/org/sims2/port/StoriesControls.java').read_text(encoding='utf-8')
    tick=controls.index('    private final Runnable tick=');tick=controls[tick:controls.index('    }};\n',tick)+8]
    button=controls[controls.index('        buildButtons=new BuildButtons(activity'):controls.index('        testingCheats=new CheckBox(activity);')]
    sources['org/sims2/port/ToolWheel.java']=(ROOT/'android/app/src/org/sims2/port/ToolWheel.java').read_text(encoding='utf-8')
    sources['org/sims2/port/StoriesCtrlCheck.java']=STORIES_CTRL.replace('/* PRODUCTION */',tick+'    StoriesCtrlCheck(){float density=activity.getResources().getDisplayMetrics().density;'+button+'}\n'
        +''.join(method(controls,s)+'\n' for s in ('private boolean toolScope(','private void closeToolWheel(','private void showToolWheel(','void back(','void focus(','void pause('))).replace('GameInput.attached(this)','attached()')
    style=ET.parse(ROOT/'android/app/res/values/styles.xml').getroot().find("style[@name='PortDialog']")
    assert style is not None and style.attrib['parent']=='android:style/Theme.Material.Light.Dialog.Alert'
    colors={item.attrib['name']:item.text for item in style}
    assert colors=={'android:forceDarkAllowed':'false','android:textColorPrimary':'#FF111111','android:textColorSecondary':'#FF333333','android:colorBackground':'#FFF7F7F7'}
    translations=[]
    for folder in ('values','values-ru','values-de','values-pl'):
        translations.append({s.attrib['name']:s.text for s in ET.parse(ROOT/('android/app/res/'+folder+'/strings.xml')).getroot()})
    assert all(set(t)==set(translations[0]) for t in translations)
    for key in translations[0]:
        assert all(sorted(re.findall(r'%[12]\$[ds]',t[key]))==sorted(re.findall(r'%[12]\$[ds]',translations[0][key])) for t in translations)
    names=list(translations[1]);constants=''.join('public static final int '+name+'='+str(i)+';' for i,name in enumerate(names))
    sources['org/sims2/port/R.java']='package org.sims2.port;class R{static class drawable{static final int tool_45_degree=1;static final int tool_day_night=2;static final int tool_design=3;static final int tool_eyedropper=4;static final int tool_hand=5;static final int tool_redo=6;static final int tool_sledgehammer=7;static final int tool_top_down=8;static final int tool_undo=9;}static class style{static final int PortDialog=1234;}static class string{'+constants+'}static String[] values={'+','.join(json.dumps(translations[1][name],ensure_ascii=False) for name in names)+'};}'
    with tempfile.TemporaryDirectory(prefix='sims2-native-ui-') as folder:
        base=Path(folder);paths=[]
        for name,source in sources.items():
            p=base/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(source,encoding='utf-8');paths.append(str(p))
        subprocess.run([str(JDK/'bin/javac.exe'),'-J-Xmx512m','--release','8','-encoding','UTF-8','-d',str(base),*paths,str(ROOT/'android/app/src/org/sims2/port/TouchLayer.java')],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-Xmx192m','-cp',str(base),'org.sims2.port.TouchCheck'],check=True)
        subprocess.run([str(JDK/'bin/java.exe'),'-ea','-Xmx192m','-cp',str(base),'org.sims2.port.StoriesCtrlCheck'],check=True)
        for edition in ('PS','LS'):
            subprocess.run([str(JDK/'bin/java.exe'),'-ea','-Xmx192m','-cp',str(base),'org.sims2.port.EditionTouchCheck',edition],check=True)
    print('Selected-object-only controls, actual Activity styling/settings/text/lifecycle methods PASS')

if __name__=='__main__':main()
