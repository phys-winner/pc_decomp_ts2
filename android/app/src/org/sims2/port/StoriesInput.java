package org.sims2.port;

/** Registered by the selected NativeActivity engine; never loads a second engine. */
final class StoriesInput {
    private static native long call(int operation,long[] args,byte[] text);
    private static native Object query(int operation,long[] args);
    static int[] nativeCursorFrame(int previous){return (int[])query(71,new long[]{previous});}
    static void nativeKey(int vk,boolean down){call(1,new long[]{vk,(down?1:0)},null);}
    static void nativeMouseButton(int button,boolean down){call(2,new long[]{button,(down?1:0)},null);}
    static void nativeMouseMove(float x,float y,boolean relative){call(3,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),(relative?1:0)},null);}
    static void nativeMouseWarp(float x,float y){call(4,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y)},null);}
    static void nativeMouseWheel(int delta){call(5,new long[]{delta},null);}
    static int nativeTouchContext(){return (int)call(6,new long[]{},null);}
    static boolean nativeTouchRewards(){return call(7,new long[]{},null)!=0;}
    static int nativeTouchHitKind(float x,float y){return (int)call(8,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y)},null);}
    static boolean nativeCsPoint(float x,float y,int detents,long epoch,long expected){return call(9,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),detents,epoch,expected},null)!=0;}
    static void nativeCsCancelPoint(){call(10,new long[]{},null);}
    static int nativeCsDragBegin(int key,float x,float y,long epoch){return (int)call(11,new long[]{key,Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),epoch},null);}
    static void nativeCsDragSample(int id,int phase,float x,float y,float dx,float dy){call(12,new long[]{id,phase,Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),Float.floatToRawIntBits(dx),Float.floatToRawIntBits(dy)},null);}
    static float[] nativeTouchUiPick(float x,float y,float diameter){return (float[])query(13,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),Float.floatToRawIntBits(diameter)});}
    static long nativeTouchSwipeFeedback(){return (long)call(14,new long[]{},null);}
    static boolean nativeTouchFloorButtonUsed(){return call(15,new long[]{},null)!=0;}
    static GameActivity.WorldTarget[] nativeTouchTargets(float x,float y,int radius){
        return (GameActivity.WorldTarget[])query(16,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),radius});
    }
    static boolean nativeTouchConfirmTarget(int x,int y,long key){return call(17,new long[]{x,y,key},null)!=0;}
    static long nativeTouchToolToken(){return (long)call(18,new long[]{},null);}
    static long nativeTouchCursor(){return (long)call(19,new long[]{},null);}
    static int nativeTouchObjectCost(){return (int)call(20,new long[]{},null);}
    static boolean nativeTouchObjectPreview(long token){return call(21,new long[]{token},null)!=0;}
    static boolean nativeTestingCheats(){return call(22,new long[]{},null)!=0;}
    static long nativeTouchGameSize(){return (long)call(23,new long[]{},null);}
    static long nativeTouchLayoutEpoch(){return (long)call(24,new long[]{},null);}
    static long nativeTouchRotateObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction){return (long)call(25,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),tool,context,gameSize,layoutEpoch,direction},null);}
    static long nativeTouchRotateObjectStatus(int serial){return (long)call(26,new long[]{serial},null);}
    static boolean nativeTouchObjectHeightCapable(long token){return call(27,new long[]{token},null)!=0;}
    static long nativeTouchHeightObject(float x,float y,long tool,int context,long gameSize,long layoutEpoch,int direction){return (long)call(28,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),tool,context,gameSize,layoutEpoch,direction},null);}
    static int nativeTouchFillKind(){return (int)call(29,new long[]{},null);}
    static int nativeBuildToolMode(){return (int)call(68,new long[]{},null);}
    static int nativeTextLimit(){return (int)call(69,new long[]{},null);}
    static boolean nativeTouchTooltip(float x,float y,boolean hold){return call(70,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),hold?1:0},null)!=0;}
    static long nativeTouchFillRoom(float x,float y,long tool,int context,long gameSize,long layoutEpoch){return (long)call(30,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),tool,context,gameSize,layoutEpoch},null);}
    static long nativeTouchFillRoomStatus(int serial){return (long)call(31,new long[]{serial},null);}
    static int nativeTouchUiScale(){return (int)call(32,new long[]{},null);}
    static boolean nativeTouchSetUiScale(int percent){return call(33,new long[]{percent},null)!=0;}
    static boolean nativeTouchPanCas(float normalizedDy){return call(34,new long[]{Float.floatToRawIntBits(normalizedDy)},null)!=0;}
    static boolean nativeTouchCamera(float normalizedDx,float normalizedDy,float radians,float zoom,float pitch){return call(35,new long[]{Float.floatToRawIntBits(normalizedDx),Float.floatToRawIntBits(normalizedDy),Float.floatToRawIntBits(radians),Float.floatToRawIntBits(zoom),Float.floatToRawIntBits(pitch)},null)!=0;}
    static boolean nativeTouchPan(float fromX,float fromY,float toX,float toY){return call(36,new long[]{Float.floatToRawIntBits(fromX),Float.floatToRawIntBits(fromY),Float.floatToRawIntBits(toX),Float.floatToRawIntBits(toY)},null)!=0;}
    static void nativeTouchCameraContact(boolean active){call(37,new long[]{(active?1:0)},null);}
    static boolean nativeTouchScroll(float x,float y,int amount,int context,long gameSize,long layoutEpoch){return call(38,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),amount,context,gameSize,layoutEpoch},null)!=0;}
    static long nativeTouchScrollOwner(){return (long)call(39,new long[]{},null);}
    static void nativeTouchStopFling(){call(40,new long[]{},null);}
    static boolean nativeTouchFling(float x,float y,int amount,int context,long gameSize,long layoutEpoch,long owner){return call(41,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),amount,context,gameSize,layoutEpoch,owner},null)!=0;}
    static boolean nativeTouchCatalogInfo(float x,float y,int context,long gameSize,long layoutEpoch){return call(42,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y),context,gameSize,layoutEpoch},null)!=0;}
    static boolean nativeTouchClearCatalog(){return call(43,new long[]{},null)!=0;}
    static boolean nativeTouchToolMenu(int action,int context,long gameSize,long layoutEpoch){return call(44,new long[]{action,context,gameSize,layoutEpoch},null)!=0;}
    static byte[] nativeTouchReadText(float x,float y){return (byte[])query(45,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y)});}
    static long nativeTouchReplaceText(byte[] utf8){return (long)call(46,new long[]{},utf8);}
    static long nativeTouchReplaceTextStatus(int serial){return (long)call(47,new long[]{serial},null);}
    static void nativeTouchCancelText(){call(48,new long[]{},null);}
    static int nativeUiScale(){return (int)call(49,new long[]{},null);}
    static boolean nativeSetUiScale(int percent){return call(50,new long[]{percent},null)!=0;}
    static byte[] nativeReadText(float x,float y){return (byte[])query(51,new long[]{Float.floatToRawIntBits(x),Float.floatToRawIntBits(y)});}
    static long nativeReplaceText(byte[] utf8){return (long)call(52,new long[]{},utf8);}
    static long nativeReplaceTextStatus(int serial){return (long)call(53,new long[]{serial},null);}
    static void nativeCancelText(){call(54,new long[]{},null);}
    static String nativeCapabilities(){return (String)query(55,new long[]{});}
    static long nativeFrameTimes(int[] intervals){
        long[] data=(long[])query(56,new long[]{intervals.length});
        if(data==null||data.length==0)return 0;
        int n=Math.min(intervals.length,data.length-1);
        for(int i=0;i<n;++i)intervals[i]=(int)data[i+1];
        java.util.Arrays.fill(intervals,n,intervals.length,0);return data[0];
    }
    static String nativeGpuStrings(){return (String)query(57,new long[]{});}
    static int nativeFpsLimit(){return (int)call(58,new long[]{},null);}
    static int nativeCheatExecute(byte[] command){return (int)call(61,new long[]{},command);}
    static String[] nativeCheatRows(){return (String[])query(62,new long[]{});}
    static void nativeCheatCancel(){call(63,new long[]{},null);}
    static boolean nativeMinimalGraphics(){return call(64,new long[]{},null)!=0;}
    static boolean nativeSetMinimalGraphics(boolean on){return call(65,new long[]{on?1:0},null)!=0;}
    static boolean nativeNeighborhoodActive(boolean interaction){return call(66,new long[]{interaction?1:0},null)!=0;}
    static boolean nativeNeighborhoodBackground(){return call(67,new long[]{},null)!=0;}
    static void nativeLowMemory(){call(60,new long[]{},null);}
    static String nativeRenderer(){
        switch((int)call(59,new long[]{},null)){
            case 1:return "gles";case 2:return "vulkan";case 3:return "vulkan (turnip)";
            case 4:return "vulkan (panvk)";default:return "initializing";
        }
    }
}
