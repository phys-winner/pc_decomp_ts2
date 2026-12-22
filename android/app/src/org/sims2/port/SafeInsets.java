package org.sims2.port;
/** Common system-bar, display-cutout and rounded-corner clearance. */
final class SafeInsets {
    static android.graphics.Rect read(android.view.WindowInsets insets){
        int left,top,right,bottom;
        if(android.os.Build.VERSION.SDK_INT>=30){android.graphics.Insets safe=insets.getInsets(android.view.WindowInsets.Type.systemBars()|android.view.WindowInsets.Type.displayCutout());
            left=safe.left;top=safe.top;right=safe.right;bottom=safe.bottom;}
        else{left=insets.getSystemWindowInsetLeft();top=insets.getSystemWindowInsetTop();right=insets.getSystemWindowInsetRight();bottom=insets.getSystemWindowInsetBottom();}
        if(android.os.Build.VERSION.SDK_INT>=28&&android.os.Build.VERSION.SDK_INT<30&&insets.getDisplayCutout()!=null){
            android.view.DisplayCutout cutout=insets.getDisplayCutout();
            left=Math.max(left,cutout.getSafeInsetLeft());top=Math.max(top,cutout.getSafeInsetTop());
            right=Math.max(right,cutout.getSafeInsetRight());bottom=Math.max(bottom,cutout.getSafeInsetBottom());
        }
        if(android.os.Build.VERSION.SDK_INT>=31){
            for(int corner=0;corner<4;++corner){
                android.view.RoundedCorner rounded=insets.getRoundedCorner(corner);
                if(rounded==null)continue;
                int inset=(int)Math.ceil(rounded.getRadius()*(1-Math.sqrt(.5)));
                if(corner==0||corner==3)left=Math.max(left,inset);else right=Math.max(right,inset);
                if(corner<2)top=Math.max(top,inset);else bottom=Math.max(bottom,inset);
            }
        }
        return new android.graphics.Rect(left,top,right,bottom);
    }
}
