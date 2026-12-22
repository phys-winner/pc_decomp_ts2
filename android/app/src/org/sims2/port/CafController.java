package org.sims2.port;

/** Controller model rotation uses the same original LMB drag/wheel as CAF touch. */
final class CafController {
    interface Owner {
        int context(); long epoch(); long size(); int hit(float x,float y);
        void move(float x,float y); void button(boolean down); void wheel(int delta);
    }
    private final Owner owner;
    private boolean held;
    private float x,y,zoomRest;
    private long epoch,size;
    CafController(Owner owner){this.owner=owner;}
    void cancel(){if(held){held=false;owner.button(false);}zoomRest=0;}
    private boolean current(){return owner.context()==TouchLayer.CAS&&owner.epoch()==epoch&&owner.size()==size;}
    void step(float delta,float zoom,float pointerX,float pointerY){
        if(!Float.isFinite(delta)||!Float.isFinite(zoom)||Math.abs(delta)>1||Math.abs(zoom)>1
                ||!Float.isFinite(pointerX)||!Float.isFinite(pointerY)||pointerX<0||pointerX>1||pointerY<0||pointerY>1
                ||owner.context()!=TouchLayer.CAS){cancel();return;}
        if(held&&!current()){cancel();return;}
        if(delta==0){if(held){held=false;owner.button(false);}}
        else{
            if(!held){
                epoch=owner.epoch();size=owner.size();x=pointerX;y=pointerY;
                if((owner.hit(x,y)&3)!=2||!current())return;
                owner.move(x,y);if(!current())return;
                held=true;owner.button(true);if(!current()){cancel();return;}
            }
            x=Math.max(.002f,Math.min(.998f,x+delta));owner.move(x,y);
            if(!current()){cancel();return;}
        }
        if(zoom==0){zoomRest=0;return;}
        epoch=owner.epoch();size=owner.size();
        if((owner.hit(pointerX,pointerY)&3)!=2||!current()){cancel();return;}
        zoomRest=Math.max(-8,Math.min(8,zoomRest+zoom*7));int ticks=(int)zoomRest;
        if(ticks!=0){if(!held)owner.move(pointerX,pointerY);if(current())owner.wheel(ticks*120);zoomRest-=ticks;}
    }
}
