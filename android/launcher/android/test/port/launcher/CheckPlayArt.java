package port.launcher;

import java.awt.*;
import java.awt.geom.*;
import java.awt.image.BufferedImage;
import java.io.File;
import java.util.ArrayList;
import javax.imageio.ImageIO;

/** Host preview adapter. Drawing methods below are inserted verbatim from production Ui.java.
 *  This exercises the actual paths and motifs, but Android text measurement/ripples need a device. */
public final class CheckPlayArt {
    static final class Paint {
        static final int ANTI_ALIAS_FLAG = 1;
        enum Style {FILL, STROKE}
        int color; float stroke = 1; Style style = Style.FILL;
        Paint(int flags) { }
        void setColor(int value) { color = value; }
        void setAlpha(int alpha) { color = (color & 0xFFFFFF) | ((alpha & 255) << 24); }
        void setStyle(Style value) { style = value; }
        void setStrokeWidth(float value) { stroke = value; }
    }
    static final class Color { static final int BLACK = 0xff000000, WHITE = 0xffffffff; }
    static final class Path {
        Path2D.Float path = new Path2D.Float();
        void reset() { path.reset(); }
        void moveTo(float x,float y) { path.moveTo(x,y); }
        void lineTo(float x,float y) { path.lineTo(x,y); }
        void cubicTo(float a,float b,float c,float d,float e,float f) { path.curveTo(a,b,c,d,e,f); }
        void quadTo(float a,float b,float c,float d) { path.quadTo(a,b,c,d); }
        void close() { path.closePath(); }
    }
    static final class Bounds {
        int left,top,w,h;
        int width() { return w; } int height() { return h; }
    }
    abstract class Drawable {
        Bounds getBounds() { Bounds b = new Bounds(); b.w = width; b.h = height; return b; }
        abstract void draw(Canvas c);
        public abstract void setAlpha(int a);
        public abstract void setColorFilter(Object filter);
        public abstract int getOpacity();
    }
    static final class Canvas {
        Graphics2D g;
        final ArrayList<Graphics2D> stack = new ArrayList<>();
        Canvas(Graphics2D value) { g = value; }
        int save() { stack.add(g); g = (Graphics2D)g.create(); return stack.size(); }
        void restoreToCount(int count) { while (stack.size() >= count) { g.dispose(); g = stack.remove(stack.size()-1); } }
        void translate(float x,float y) { g.translate(x,y); }
        void rotate(float angle,float x,float y) { g.rotate(Math.toRadians(angle),x,y); }
        void clipPath(Path p) { g.clip(p.path); }
        void draw(Shape shape,Paint p) {
            g.setColor(new java.awt.Color(p.color,true)); g.setStroke(new BasicStroke(p.stroke,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
            if (p.style == Paint.Style.FILL) g.fill(shape); else g.draw(shape);
        }
        void drawPath(Path p,Paint b) { draw(p.path,b); }
        void drawRect(float l,float t,float r,float b,Paint p) { draw(new Rectangle2D.Float(l,t,r-l,b-t),p); }
        void drawCircle(float x,float y,float r,Paint p) { drawOval(x-r,y-r,x+r,y+r,p); }
        void drawOval(float l,float t,float r,float b,Paint p) { draw(new Ellipse2D.Float(l,t,r-l,b-t),p); }
        void drawLine(float a,float b,float c,float d,Paint p) {
            g.setColor(new java.awt.Color(p.color,true)); g.setStroke(new BasicStroke(p.stroke)); g.draw(new Line2D.Float(a,b,c,d));
        }
    }
    static final class SystemClock { static long uptimeMillis() { return 800; } }
    static final class View { static final int VISIBLE = 0; }
    private final Paint paint = new Paint(1);
    private final Path clip = new Path(), water = new Path(), plumbob = new Path();
    private int width, height, particleStyle, particles, motifFill, motifEdge;
    private float waterTilt, tilt, ripple;
    private final PlayParticles field;
    private final float[] particleX, particlePhase;
    private final float starX, starY;
    CheckPlayArt(int style) {
        particleStyle = style; field = new PlayParticles(new java.util.Random(117 + style));
        particleX = field.x; particlePhase = field.phase; starX = field.starX; starY = field.starY;
    }
    float dp(float value) { return value; }
    int getWidth() { return width; } int getHeight() { return height; }
    boolean hasWindowFocus() { return false; } int getWindowVisibility() { return 0; }
    boolean isShown() { return true; } void postInvalidateDelayed(int delay) { }

    /* PRODUCTION_METHODS */

    private BufferedImage render(int w, int h, String label, String state) {
        width = w; height = h;
        BufferedImage image = new BufferedImage(w,h,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g = image.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
        Canvas canvas = new Canvas(g);
        clip.reset();
        if (particleStyle >= 6) { motifPath(clip,w,h); motifBackground(false).draw(canvas); }
        else {
            clip.path.append(new RoundRectangle2D.Float(0,0,w,h,28,28),false);
            paint.setColor(motifFill); canvas.drawPath(clip,paint);
            paint.setStyle(Paint.Style.STROKE); paint.setStrokeWidth(2); paint.setColor(motifEdge); canvas.drawPath(clip,paint); paint.setStyle(Paint.Style.FILL);
        }
        int saved = canvas.save(); canvas.clipPath(clip);
        if (state.equals("disabled")) { /* Android suppresses animated foregrounds on disabled views. */ }
        else if (particleStyle == 3) drawWater(canvas,field.start,false);
        else if (particleStyle == 4) {
            for (int i=0;i<particleX.length;i++) {
                float age = (field.start + particlePhase[i]) % 1;
                drawPlumbob(canvas,w*particleX[i],h*(.5f+.25f*(float)Math.sin((age+particlePhase[i])*Math.PI*2)),(float)Math.sin(age*Math.PI));
            }
        } else drawMotifs(canvas,field.start);
        if (state.equals("pressed")) { paint.setColor(0x38ffffff); canvas.drawRect(0,0,w,h,paint); }
        canvas.restoreToCount(saved);
        Font font = new Font("Dialog",Font.BOLD,18);
        g.setFont(font); g.setColor(new java.awt.Color(0xfff3f5ff,true));
        String[] lines = label.split("\\n");
        for (int i=0;i<lines.length;i++) {
            java.awt.font.TextLayout text = new java.awt.font.TextLayout(lines[i],font,g.getFontRenderContext());
            text.draw(g,(w-text.getAdvance())/2,h/2f+(i-(lines.length-1)/2f)*23+6);
        }
        g.dispose();
        if (state.equals("disabled")) {
            BufferedImage faded = new BufferedImage(w,h,BufferedImage.TYPE_INT_ARGB); Graphics2D out = faded.createGraphics();
            out.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER,.42f)); out.drawImage(image,0,0,null); out.dispose(); image = faded;
        }
        return image;
    }
    public static void main(String[] args) throws Exception {
        File out = new File(args[0]); out.mkdirs();
        String[] names = {"legacy","castaway","petstories","lifestories"}; int[] styles = {4,3,6,7};
        String[] states = {"normal","pressed","disabled","long","rtl"};
        for (int edition=0;edition<4;edition++) {
            CheckPlayArt art = new CheckPlayArt(styles[edition]);
            art.motifFill = (int)Long.parseLong(args[1+edition*3],16);
            art.motifEdge = (int)Long.parseLong(args[2+edition*3],16);
            art.particles = (int)Long.parseLong(args[3+edition*3],16);
            for (int w : new int[]{200,440}) {
                BufferedImage sheet = new BufferedImage(w+24,states.length*126,BufferedImage.TYPE_INT_RGB);
                Graphics2D g=sheet.createGraphics(); g.setColor(new java.awt.Color(0x102544)); g.fillRect(0,0,sheet.getWidth(),sheet.getHeight());
                for (int i=0;i<states.length;i++) {
                    String state=states[i]; String label=state.equals("long") ? "Zurück zum Spiel\\nund weiterspielen".replace("\\n","\n") : state.equals("rtl") ? "המשך לשחק" : "Play";
                    BufferedImage button=art.render(w,86,label,state); g.drawImage(button,12,i*126+28,null);
                    g.setFont(new Font("Dialog",Font.PLAIN,12)); g.setColor(java.awt.Color.WHITE);g.drawString(names[edition]+" / "+state,12,i*126+17);
                }
                g.dispose(); ImageIO.write(sheet,"png",new File(out,names[edition]+"-"+w+".png"));
            }
        }
        System.out.println("PASS actual production button paths and motifs rendered through Java2D (8 PNG sheets, normal/pressed/disabled/long/RTL)");
    }
}
