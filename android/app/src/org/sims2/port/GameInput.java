package org.sims2.port;

/** One gesture policy; only the owner/engine boundary changes between editions. */
final class GameInput {
    private static native int[] nativeCursorFrame(int previous);
    static int[] cursorFrame(int previous) {
        Backend selectedBackend=backend;
        return selectedBackend!=null?selectedBackend.nativeCursorFrame(previous):nativeCursorFrame(previous);
    }
    private static final java.util.concurrent.atomic.AtomicLong inputSerial=new java.util.concurrent.atomic.AtomicLong();
    static long inputSerial(){return inputSerial.get();}
    interface Backend {
        default int[] nativeCursorFrame(int previous){return null;}
        void nativeKey(int vk,boolean down);
        void nativeMouseButton(int button,boolean down);
        void nativeMouseMove(float x,float y,boolean relative);
        void nativeMouseWarp(float x,float y);
        void nativeMouseWheel(int delta);
        int nativeTouchContext();
        boolean nativeTouchRewards();
        int nativeTouchHitKind(float x,float y);
        boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected);
        void nativeCsCancelPoint();
        int nativeCsDragBegin(int key,float x,float y,long epoch);
        void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy);
        float[] nativeTouchUiPick(float x,float y,float diameter);
        long nativeTouchSwipeFeedback();
        boolean nativeTouchFloorButtonUsed();
        GameActivity.WorldTarget[] nativeTouchTargets(float x,float y,int radius);
        boolean nativeTouchConfirmTarget(int x,int y,long key);
        long nativeTouchToolToken();
        long nativeTouchCursor();
        int nativeTouchObjectCost();
        boolean nativeTouchObjectPreview(long token);
        boolean nativeTestingCheats();
        long nativeTouchGameSize();
        long nativeTouchLayoutEpoch();
        long nativeTouchRotateObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction);
        long nativeTouchRotateObjectStatus(int serial);
        boolean nativeTouchObjectHeightCapable(long token);
        long nativeTouchHeightObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction);
        int nativeTouchFillKind();
        int nativeBuildToolMode();
        boolean nativeTouchTooltip(float x,float y,boolean hold);
        long nativeTouchFillRoom(float x,float y,long tool,int context,long gameSize,long layoutEpoch);
        long nativeTouchFillRoomStatus(int serial);
        int nativeTouchUiScale();
        boolean nativeTouchSetUiScale(int percent);
        boolean nativeTouchPanCas(float normalizedDy);
        boolean nativeTouchCamera(float normalizedDx,float normalizedDy,float radians,float zoom,float pitch);
        boolean nativeTouchPan(float fromX,float fromY,float toX,float toY);
        void nativeTouchCameraContact(boolean active);
        boolean nativeTouchScroll(float x,float y,int amount,int context,long gameSize,long layoutEpoch);
        long nativeTouchScrollOwner();
        void nativeTouchStopFling();
        boolean nativeTouchFling(float x,float y,int amount,int context,long gameSize,long layoutEpoch,long owner);
        boolean nativeTouchCatalogInfo(float x,float y,int context,long gameSize,long layoutEpoch);
        boolean nativeTouchClearCatalog();
        boolean nativeTouchToolMenu(int action,int context,long gameSize,long layoutEpoch);
        byte[] nativeTouchReadText(float x,float y);
        long nativeTouchReplaceText(byte[] utf8);
        long nativeTouchReplaceTextStatus(int serial);
        void nativeTouchCancelText();
        String text(int resource,Object...args);
        void touchNotice(String text);
        void touchCheatMenuHint();
        void touchSettingsRequested();
        void touchTextRequested(float x,float y);
        void touchObjectControlsChanged();
        void touchCheatsRequested();
        void logTouchDrop(String message);
        void chooseWorldTarget(GameActivity.WorldTarget[] targets,long gameSize,java.util.function.BooleanSupplier current,java.util.function.Consumer<GameActivity.WorldTarget> choose);
    }
    private static volatile Backend backend;
    static void attach(Backend owner){if(backend!=owner)inputSerial.incrementAndGet();backend=owner;}
    /** Without its backend a Stories process has no native input: the GameActivity fallback does not exist there. */
    static boolean attached(Backend owner){return backend==owner;}
    static void detach(Backend owner){if(backend==owner){inputSerial.incrementAndGet();backend=null;}}
    static void nativeKey(int vk,boolean down) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeKey(vk,down);return;}
        GameActivity.nativeKey(vk,down);
    }
    /** Before the Escape of Back: with nothing to cancel it opens the "..." drawer in Life Stories too, not
     *  the hotkey help (help_hook in stories_controls.c). The other games do that themselves. */
    static void backEscape() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null)selectedBackend.nativeKey(0x11B,true);
    }
    private static int mouseButtons;
    static boolean mouseHeld(){return mouseButtons!=0;}
    static void nativeMouseButton(int button,boolean down) {
        inputSerial.incrementAndGet();
        mouseButtons=down?mouseButtons|1<<button:mouseButtons&~(1<<button);
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeMouseButton(button,down);return;}
        GameActivity.nativeMouseButton(button,down);
    }
    static void nativeMouseMove(float x,float y,boolean relative) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeMouseMove(x,y,relative);return;}
        GameActivity.nativeMouseMove(x,y,relative);
    }
    static void nativeMouseWarp(float x,float y) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeMouseWarp(x,y);return;}
        GameActivity.nativeMouseWarp(x,y);
    }
    static void nativeMouseWheel(int delta) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeMouseWheel(delta);return;}
        GameActivity.nativeMouseWheel(delta);
    }
    static int nativeTouchContext() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchContext();}
        return GameActivity.nativeTouchContext();
    }
    static boolean nativeTouchRewards() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchRewards();}
        return GameActivity.nativeTouchRewards();
    }
    static int nativeTouchHitKind(float x,float y) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchHitKind(x,y);}
        return GameActivity.nativeTouchHitKind(x,y);
    }
    static boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeCsPoint(x,y,detents,epoch,expected);}
        return GameActivity.nativeCsPoint(x,y,detents,epoch,expected);
    }
    static void nativeCsCancelPoint() {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeCsCancelPoint();return;}
        GameActivity.nativeCsCancelPoint();
    }
    static int nativeCsDragBegin(int key,float x,float y,long epoch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeCsDragBegin(key,x,y,epoch);}
        return GameActivity.nativeCsDragBegin(key,x,y,epoch);
    }
    static void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeCsDragSample(id,phase,x,y,dx,dy);return;}
        GameActivity.nativeCsDragSample(id,phase,x,y,dx,dy);
    }
    static float[] nativeTouchUiPick(float x,float y,float diameter) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchUiPick(x,y,diameter);}
        return GameActivity.nativeTouchUiPick(x,y,diameter);
    }
    static long nativeTouchSwipeFeedback() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchSwipeFeedback();}
        return GameActivity.nativeTouchSwipeFeedback();
    }
    static boolean nativeTouchFloorButtonUsed() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchFloorButtonUsed();}
        return GameActivity.nativeTouchFloorButtonUsed();
    }
    static GameActivity.WorldTarget[] nativeTouchTargets(float x,float y,int radius) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchTargets(x,y,radius);}
        return GameActivity.nativeTouchTargets(x,y,radius);
    }
    static boolean nativeTouchConfirmTarget(int x,int y,long key) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchConfirmTarget(x,y,key);}
        return GameActivity.nativeTouchConfirmTarget(x,y,key);
    }
    static long nativeTouchToolToken() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchToolToken();}
        return GameActivity.nativeTouchToolToken();
    }
    static long nativeTouchCursor() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchCursor();}
        return GameActivity.nativeTouchCursor();
    }
    static int nativeTouchObjectCost() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchObjectCost();}
        return GameActivity.nativeTouchObjectCost();
    }
    static boolean nativeTouchObjectPreview(long token) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchObjectPreview(token);}
        return GameActivity.nativeTouchObjectPreview(token);
    }
    static boolean nativeTestingCheats() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTestingCheats();}
        return GameActivity.nativeTestingCheats();
    }
    static long nativeTouchGameSize() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchGameSize();}
        return GameActivity.nativeTouchGameSize();
    }
    static long nativeTouchLayoutEpoch() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchLayoutEpoch();}
        return GameActivity.nativeTouchLayoutEpoch();
    }
    static long nativeTouchRotateObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchRotateObject(x,y,tool,context,gameSize,layoutEpoch,direction);}
        return GameActivity.nativeTouchRotateObject(x,y,tool,context,gameSize,layoutEpoch,direction);
    }
    static long nativeTouchRotateObjectStatus(int serial) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchRotateObjectStatus(serial);}
        return GameActivity.nativeTouchRotateObjectStatus(serial);
    }
    static boolean nativeTouchObjectHeightCapable(long token) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchObjectHeightCapable(token);}
        return GameActivity.nativeTouchObjectHeightCapable(token);
    }
    static long nativeTouchHeightObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchHeightObject(x,y,tool,context,gameSize,layoutEpoch,direction);}
        return GameActivity.nativeTouchHeightObject(x,y,tool,context,gameSize,layoutEpoch,direction);
    }
    static int nativeBuildToolMode() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeBuildToolMode();}
        return GameActivity.nativeBuildToolMode();
    }
    /** The town's decoration tool, S2_DECO_* in the low two bits. Pet and Life Stories have no decorations in the town. */
    static int nativeDecorationToken() {return backend!=null?0:GameActivity.nativeDecorationToken();}
    static int nativeRemoveDecoration(int token,float x,float y,long gameSize,long layoutEpoch,int probe) {
        inputSerial.incrementAndGet();
        return backend==null?GameActivity.nativeRemoveDecoration(token,x,y,gameSize,layoutEpoch,probe):0;
    }
    static int nativeDecorationResult(int serial) {
        return backend==null?GameActivity.nativeDecorationResult(serial):-1;
    }
    /** The game's own tooltip of the button at this point, if it has one: ui_tips.c. */
    static boolean nativeTouchTooltip(float x,float y,boolean hold) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchTooltip(x,y,hold);}
        return GameActivity.nativeTouchTooltip(x,y,hold);
    }
    static int nativeTouchFillKind() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchFillKind();}
        return GameActivity.nativeTouchFillKind();
    }
    static long nativeTouchFillRoom(float x,float y,long tool,int context,long gameSize,long layoutEpoch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchFillRoom(x,y,tool,context,gameSize,layoutEpoch);}
        return GameActivity.nativeTouchFillRoom(x,y,tool,context,gameSize,layoutEpoch);
    }
    static long nativeTouchFillRoomStatus(int serial) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchFillRoomStatus(serial);}
        return GameActivity.nativeTouchFillRoomStatus(serial);
    }
    static int nativeTouchUiScale() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchUiScale();}
        return GameActivity.nativeTouchUiScale();
    }
    static boolean nativeTouchSetUiScale(int percent) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchSetUiScale(percent);}
        return GameActivity.nativeTouchSetUiScale(percent);
    }
    static boolean nativeTouchPanCas(float normalizedDy) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchPanCas(normalizedDy);}
        return GameActivity.nativeTouchPanCas(normalizedDy);
    }
    static boolean nativeTouchCamera(float normalizedDx,float normalizedDy,float radians,float zoom,float pitch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchCamera(normalizedDx,normalizedDy,radians,zoom,pitch);}
        return GameActivity.nativeTouchCamera(normalizedDx,normalizedDy,radians,zoom,pitch);
    }
    static boolean nativeTouchPan(float fromX,float fromY,float toX,float toY) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchPan(fromX,fromY,toX,toY);}
        return GameActivity.nativeTouchPan(fromX,fromY,toX,toY);
    }
    static void nativeTouchCameraContact(boolean active) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeTouchCameraContact(active);return;}
        GameActivity.nativeTouchCameraContact(active);
    }
    static boolean nativeTouchScroll(float x,float y,int amount,int context,long gameSize,long layoutEpoch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchScroll(x,y,amount,context,gameSize,layoutEpoch);}
        return GameActivity.nativeTouchScroll(x,y,amount,context,gameSize,layoutEpoch);
    }
    static long nativeTouchScrollOwner() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchScrollOwner();}
        return GameActivity.nativeTouchScrollOwner();
    }
    static void nativeTouchStopFling() {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeTouchStopFling();return;}
        GameActivity.nativeTouchStopFling();
    }
    static boolean nativeTouchFling(float x,float y,int amount,int context,long gameSize,long layoutEpoch,long owner) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchFling(x,y,amount,context,gameSize,layoutEpoch,owner);}
        return GameActivity.nativeTouchFling(x,y,amount,context,gameSize,layoutEpoch,owner);
    }
    static boolean nativeTouchCatalogInfo(float x,float y,int context,long gameSize,long layoutEpoch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchCatalogInfo(x,y,context,gameSize,layoutEpoch);}
        return GameActivity.nativeTouchCatalogInfo(x,y,context,gameSize,layoutEpoch);
    }
    static boolean nativeTouchClearCatalog() {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchClearCatalog();}
        return GameActivity.nativeTouchClearCatalog();
    }
    static boolean nativeTouchToolMenu(int action,int context,long gameSize,long layoutEpoch) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchToolMenu(action,context,gameSize,layoutEpoch);}
        return GameActivity.nativeTouchToolMenu(action,context,gameSize,layoutEpoch);
    }
    static byte[] nativeTouchReadText(float x,float y) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchReadText(x,y);}
        return GameActivity.nativeTouchReadText(x,y);
    }
    static long nativeTouchReplaceText(byte[] utf8) {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchReplaceText(utf8);}
        return GameActivity.nativeTouchReplaceText(utf8);
    }
    static long nativeTouchReplaceTextStatus(int serial) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.nativeTouchReplaceTextStatus(serial);}
        return GameActivity.nativeTouchReplaceTextStatus(serial);
    }
    static void nativeTouchCancelText() {
        inputSerial.incrementAndGet();
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.nativeTouchCancelText();return;}
        GameActivity.nativeTouchCancelText();
    }
    static String text(int resource,Object...args) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){return selectedBackend.text(resource,args);}
        return GameActivity.text(resource,args);
    }
    static void touchNotice(String text) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchNotice(text);return;}
        GameActivity.touchNotice(text);
    }
    static void touchCheatMenuHint() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchCheatMenuHint();return;}
        GameActivity.touchCheatMenuHint();
    }
    static void touchSettingsRequested() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchSettingsRequested();return;}
        GameActivity.touchSettingsRequested();
    }
    static void touchTextRequested(float x,float y) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchTextRequested(x,y);return;}
        GameActivity.touchTextRequested(x,y);
    }
    static void touchObjectControlsChanged() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchObjectControlsChanged();return;}
        GameActivity.touchObjectControlsChanged();
    }
    static void touchCheatsRequested() {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.touchCheatsRequested();return;}
        GameActivity.touchCheatsRequested();
    }
    static void logTouchDrop(String message) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.logTouchDrop(message);return;}
        GameActivity.logTouchDrop(message);
    }
    static void chooseWorldTarget(GameActivity.WorldTarget[] targets,long gameSize,java.util.function.BooleanSupplier current,java.util.function.Consumer<GameActivity.WorldTarget> choose) {
        Backend selectedBackend=backend;
        if(selectedBackend!=null){selectedBackend.chooseWorldTarget(targets,gameSize,current,choose);return;}
        GameActivity.chooseWorldTarget(targets,gameSize,current,choose);
    }
}
