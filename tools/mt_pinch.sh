#!/system/bin/sh
# Android shell. Coordinates and distance are pixels on the rotated default display.
set -eu
fail() { echo "$*" >&2; exit 1; }
[ "$#" = 4 ] || fail "usage: mt_pinch.sh pinch_in|pinch_out|pan center_x center_y distance"
case "$1" in pinch_in|pinch_out|pan) ;; *) fail "unknown gesture";; esac
for n in "$2" "$3" "$4"; do
    case "$n" in ''|*[!0-9]*|0[0-9]*) fail "expected unsigned decimal pixels";; esac
    [ "${#n}" -le 5 ] || fail "coordinate too large"
done
[ "$4" -ge 8 ] || fail "distance must be at least 8 pixels"
if [ "$(id -u)" != 0 ]; then
    case "$0" in /*) ;; *) fail "invoke with an absolute script path";; esac
    case "$0" in *[!a-zA-Z0-9_./-]*) fail "unsupported script path";; esac
    exec su -c "sh $0 $1 $2 $3 $4"
fi

# Match capabilities within a single device. DIRECT excludes indirect touchpads.
caps=$(getevent -pl | awk '
function emit() {
    if (direct && has_slot && tracking && xmax>xmin && ymax>ymin)
        print dev, xmin, xmax, ymin, ymax, btn+0, pressure+0, major+0
}
function field(name, i) {
    for(i=1;i<NF;i++) if($i==name){gsub(/,/,"",$(i+1));return $(i+1)+0}
    return 0
}
/^add device/ {emit();dev=$NF;direct=has_slot=tracking=btn=xmax=xmin=ymax=ymin=pressure=major=0}
/INPUT_PROP_DIRECT/ {direct=1}
/ABS_MT_SLOT/ {has_slot=(field("min")==0 && field("max")>=1)}
/ABS_MT_TRACKING_ID/ {tracking=1}
/ABS_MT_POSITION_X/ {xmin=field("min");xmax=field("max")}
/ABS_MT_POSITION_Y/ {ymin=field("min");ymax=field("max")}
/ABS_MT_PRESSURE/ {pressure=int((field("min")+field("max")+1)/2)}
/ABS_MT_TOUCH_MAJOR/ {major=field("min")+1; if(major>field("max"))major=0}
/BTN_TOUCH/ {btn=1}
END {emit()}')
action=$1; cx=$2; cy=$3; dist=$4
set -- $caps
[ "$#" = 8 ] || fail "expected exactly one direct two-slot touchscreen; candidates: $caps"
dev=$1; xmin=$2; xmax=$3; ymin=$4; ymax=$5; btn=$6; pressure=$7; major=$8
size=$(wm size | awk '/size:/ {s=$NF} END {print s}')
w=${size%x*}; h=${size#*x}
input_rotation() {
    awk '
    /SurfaceOrientation:/ && $2 ~ /^[0-3]$/ && legacy=="" {legacy=$2}
    /Viewport/ && /displayId=0([,[:space:]]|$)/ && match($0,/orientation=[0-3]([,[:space:]]|$)/) {
        print substr($0,RSTART+12,1); found=1; exit
    }
    END {if (!found && legacy!="") print legacy}'
}
rot=$(dumpsys input | input_rotation)
if [ -z "$rot" ]; then
    rot=$(dumpsys display | awk '/mDisplayInfo=DisplayInfo.*displayId 0,/ {
        for(i=1;i<NF;i++) if($i=="rotation"){gsub(/,/,"",$(i+1));print $(i+1);exit}
    }')
fi
case "$rot" in 0|2) lw=$w; lh=$h;; 1|3) lw=$h; lh=$w;; *) fail "cannot read display rotation";; esac
[ "$lw" -gt 1 ] && [ "$lh" -gt 1 ] || fail "invalid display dimensions"
ev() { sendevent "$dev" "$@"; }
sync_frame() { ev 0 0 0; }
contact() {
    ev 3 47 "$1"; ev 3 57 "$2"
    if [ "$pressure" -gt 0 ]; then ev 3 58 "$pressure"; fi
    if [ "$major" -gt 0 ]; then ev 3 48 "$major"; fi
}
point() {
    case "$rot" in
      0) u=$1; v=$2;; 1) u=$((w-1-$2)); v=$1;;
      2) u=$((w-1-$1)); v=$((h-1-$2));; 3) u=$2; v=$((h-1-$1));;
    esac
    ev 3 53 $((xmin+u*(xmax-xmin)/(w-1)))
    ev 3 54 $((ymin+v*(ymax-ymin)/(h-1)))
}
coords() {
    case "$action" in
      pinch_out) half=$((dist/4 + dist*3*$1/80)); offset=0;;
      pinch_in) half=$((dist/4 + dist*3*(20-$1)/80)); offset=0;;
      pan) half=$((dist/3)); offset=$((dist*$1/20-dist/2));;
    esac
    left=$((cx+offset-half)); right=$((cx+offset+half))
    [ "$left" -ge 0 ] && [ "$right" -lt "$lw" ] && [ "$cy" -lt "$lh" ] || fail "gesture crosses screen edge"
}
coords 20
coords 0
release() {
    set +e
    ev 3 47 1; ev 3 57 -1; ev 3 47 0; ev 3 57 -1
    if [ "$btn" = 1 ]; then ev 1 330 0; fi
    sync_frame
}
trap release EXIT
trap 'exit 1' HUP INT TERM
if [ "$btn" = 1 ]; then ev 1 330 1; fi
contact 0 100; point "$left" "$cy"; sync_frame
contact 1 101; point "$right" "$cy"; sync_frame
i=1
while [ "$i" -le 20 ]; do
    coords "$i"
    ev 3 47 0; point "$left" "$cy"
    ev 3 47 1; point "$right" "$cy"; sync_frame
    sleep 0.02
    i=$((i+1))
done
