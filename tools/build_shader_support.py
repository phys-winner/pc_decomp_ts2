"""Build the opt-in shared shader library (caller holds the native build lock)."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_android as build
from petstories_build import configure_abi
import shader_support

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--abi',choices=('arm32','arm64','both'),default='both')
    parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--jobs',type=int,default=4)
    args=parser.parse_args()
    if not 1<=args.jobs<=4:parser.error('Use 1..4 compiler jobs')
    for abi in (('arm64','arm32') if args.abi=='both' else (args.abi,)):
        if (args.output_dir/'CANCEL').exists():
            print('Support build cancelled by its output-directory CANCEL marker',flush=True)
            return
        configure_abi(build,abi)
        print(shader_support.build_library(build,abi,args.jobs,args.output_dir),flush=True)
if __name__=='__main__':main()
