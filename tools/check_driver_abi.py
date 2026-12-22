"""Exercise the actual imported-driver ABI readers; no GPU or driver loading."""
from pathlib import Path
import subprocess,tempfile
from check_touch import JDK,method
root=Path(__file__).resolve().parents[1]
source=(root/'android/launcher/android/src/port/launcher/VulkanDriver.java').read_text(encoding='utf-8')
methods='\n'.join(method(source,name) for name in ('static int bits(File library)','static String abiProblem(File library,'))
check='''import java.io.*;
public class DriverAbiCheck {
 METHODS
 static File elf(File dir,String name,int width,int machine)throws Exception{
  File f=new File(dir,name);byte[] h=new byte[64];h[0]=0x7f;h[1]='E';h[2]='L';h[3]='F';h[4]=(byte)(width==64?2:1);h[5]=1;h[16]=3;h[18]=(byte)machine;
  try(FileOutputStream out=new FileOutputStream(f)){out.write(h);}return f;
 }
 public static void main(String[] args)throws Exception{
  File dir=new File(args[0]),a=elf(dir,"arm64.so",64,183),b=elf(dir,"arm32.so",32,40);
  assert bits(a)==64&&bits(b)==32;
  assert abiProblem(a,true)==null&&abiProblem(b,false)==null;
  assert abiProblem(a,false).contains("64-bit")&&abiProblem(a,false).contains("32-bit");
  assert abiProblem(b,true).contains("32-bit")&&abiProblem(b,true).contains("64-bit");
  assert abiProblem(null,true)==null&&abiProblem(null,false)==null;
  assert abiProblem(elf(dir,"wrong.so",32,183),false)!=null;
  File missing=new File(dir,"missing.so");assert abiProblem(missing,true)!=null;
  File shortFile=new File(dir,"short.so");assert shortFile.createNewFile();assert abiProblem(shortFile,false)!=null;
  assert a.isFile()&&b.isFile(); // Incompatible imports and the player's global choice are never deleted or rewritten.
  System.out.println("PASS actual imported ARM32/ARM64 driver validation and effective ABI reasons; incompatible selection retained without loading");
 }
}'''.replace(' METHODS',methods)
with tempfile.TemporaryDirectory(prefix='driver-abi-',dir=root/'build/gen114/parityport/out') as name:
    folder=Path(name);file=folder/'DriverAbiCheck.java';file.write_text(check,encoding='utf-8')
    subprocess.run([str(JDK/'bin/javac.exe'),'--release','8','-d',str(folder),str(file)],check=True)
    subprocess.run([str(JDK/'bin/java.exe'),'-ea','-cp',str(folder),'DriverAbiCheck',str(folder)],check=True)
