package org.sims2.port;

/** Adapts controller drag packets to the shared, validated camera transaction. */
final class CameraDrag {
    interface Owner {
        long epoch();
        int hit(float x,float y);
        boolean pan(float x,float y,float nextX,float nextY);
        boolean orbit(float yaw,float pitch);
    }
    private final Owner owner;
    private int serial,id,button;
    private long epoch;
    private float x,y;
    CameraDrag(Owner owner){this.owner=owner;}
    int begin(int key,float x,float y,long epoch){
        cancel();
        if((key!=2&&key!=4)||!Float.isFinite(x)||!Float.isFinite(y)
                ||x<0||x>1||y<0||y>1||owner.epoch()!=epoch||(owner.hit(x,y)&3)!=2
                ||owner.epoch()!=epoch)return 0;
        if(++serial<=0)serial=1;
        id=serial;button=key;this.x=x;this.y=y;this.epoch=epoch;return id;
    }
    void sample(int expected,int phase,float x,float y,float yaw,float pitch){
        if(id==0||expected!=id)return;
        if(phase!=3||owner.epoch()!=epoch){cancel();return;}
        if(!Float.isFinite(x)||!Float.isFinite(y)||!Float.isFinite(yaw)||!Float.isFinite(pitch)){
            cancel();return;
        }
        boolean accepted=button==2?owner.pan(this.x,this.y,x,y):owner.orbit(yaw,pitch);
        if(!accepted||owner.epoch()!=epoch){cancel();return;}
        this.x=x;this.y=y;
    }
    void cancel(){id=button=0;}
}
