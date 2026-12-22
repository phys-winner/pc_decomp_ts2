"""Dependency topology plus javac/JVM verification of the real loader build copy."""
from pathlib import Path
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch
import share_lifted_packaging as p

class PackagingContracts(unittest.TestCase):
    def test_dependency_group_is_prepared_before_root(self):
        graph={'simsps':['shs_stories','simshost'],'shs_stories':['simshost'],'simshost':['simssupport'],'simssupport':[]}
        self.assertEqual(p.order(graph,'simsps'),['simssupport','simshost','shs_stories'])

    def test_graph_manifest_and_completion_marker_fail_closed(self):
        from types import SimpleNamespace
        import native_graph as graph
        prefix='assets/native/'
        def archive(*names): return SimpleNamespace(namelist=lambda:[prefix+name for name in names])
        self.assertFalse(graph.has_manifest(archive('index.txt'),prefix))
        self.assertTrue(graph.has_manifest(archive('graph.properties','graph.required'),prefix))
        for names in [('graph.required',),('graph.properties',),('graph.properties','graph.required','graph.required')]:
            with self.assertRaises(ValueError): graph.has_manifest(archive(*names),prefix)

    def test_origin_runpath_accepts_both_linker_spellings(self):
        self.assertTrue(p.origin_runpath(['$ORIGIN']))
        self.assertTrue(p.origin_runpath(['/system/lib:${ORIGIN}']))
        self.assertFalse(p.origin_runpath(['$ORIGIN-extra','/system/lib']))

    def test_missing_dependency_and_cycles_are_rejected(self):
        with self.assertRaises(ValueError):p.order({'root':['missing']},'root')
        with self.assertRaises(ValueError):p.order({'a':['b'],'b':['a']},'a')
        with self.assertRaises(ValueError):p.order({'root':['../escape'],'../escape':[]},'root')

    def test_off_switch_needs_no_manifest_or_elf_dependency(self):
        with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'0'}):
            self.assertIsNone(p.load_manifest([],{},{}))
        sources=[Path('NativeLibrary.java')]
        self.assertIs(p.java_sources(None,sources,Path('unused')),sources)

    def test_lifted_graph_cannot_be_omitted_by_java_only(self):
        import contextlib
        import io
        import build_game_apk as b
        errors=io.StringIO()
        with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1'}), \
                patch.object(sys,'argv',['build_game_apk.py','--abi','both','--java-only']), \
                contextlib.redirect_stderr(errors):
            with self.assertRaises(SystemExit) as refused: b.main()
        self.assertEqual(refused.exception.code,2)
        self.assertIn('Lifted native graphs cannot be combined',errors.getvalue())

    def test_graph_switches_reach_pinned_lifted_manifest_validation(self):
        import build_game_apk as b
        class ReachedManifest(Exception): pass
        arguments=['build_game_apk.py','--abi','both','--skip-native','--shared-support',
                   '--split-castaway','--native-graph-arm64','not-read-arm64.json',
                   '--native-graph-arm32','not-read-arm32.json']
        with patch.dict(os.environ,{'RECOMP_SHARE_LIFTED':'1','RECOMP_SHARE_MANIFEST':'not-read-manifest.json'}), patch.object(sys,'argv',arguments), \
                patch.object(p,'load_manifest',side_effect=ReachedManifest) as checked:
            with self.assertRaises(ReachedManifest): b.main()
            checked.assert_called_once()

    def test_production_receipt_retains_shader_and_lifted_dependencies(self):
        import tempfile
        from types import SimpleNamespace
        import native_graph as graph
        import shader_support
        import share_lifted_build as lifted
        output=Path(os.environ.get('S2_SHARE_PACKAGING_TEST_OUT',p.ROOT/'build/gen114/size/packaging-check'));output.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output) as temporary:
            folder=Path(temporary).resolve();root=folder/'libsimsps.so';root.write_bytes(b'root')
            support=folder/shader_support.NAME;support.write_bytes(b'support')
            common=folder/lifted.LIBRARY;common.write_bytes(b'lifted')
            shader_support.receipt(SimpleNamespace(sha_file=graph.sha),root,support)
            with patch.object(graph,'elf_info',return_value={'needed':[shader_support.NAME,lifted.LIBRARY]}):
                lifted.linked(root,{'library':str(common),'abi':'arm64','fingerprint':'a'*64})
            rows={row['name']:row for row in graph.dependencies(root)}
            self.assertEqual(set(rows),{shader_support.NAME,lifted.LIBRARY})
            self.assertEqual(rows[shader_support.NAME]['contract'],shader_support.CONTRACT)
            self.assertEqual(rows[lifted.LIBRARY]['contract'],'lifted-v2:'+'a'*64)

    def test_real_native_library_copy_and_dependency_java(self):
        import build_game_apk as b
        output=Path(os.environ.get('S2_SHARE_PACKAGING_TEST_OUT',p.ROOT/'build/gen114/size/packaging-check'));output.mkdir(parents=True,exist_ok=True)
        actual=p.ROOT/'android/app/src/org/sims2/port/NativeLibrary.java';before=actual.read_bytes()
        sources=p.java_sources({},[actual],output)
        harness=output/'DependencyContract.java'
        harness.write_text('''package org.sims2.port;
import java.io.*;import java.util.*;
public final class DependencyContract {
 public static void main(String[] args)throws Exception {
  Map<String,String[]> graph=SharedNativeLibraries.parse(new StringReader("simsps shs_stories simshost\\nshs_stories simshost\\nsimshost simssupport\\nsimssupport\\n"));
  if(!SharedNativeLibraries.order(graph,"simsps").equals(Arrays.asList("simssupport","simshost","shs_stories")))throw new AssertionError("load order");
  for(String bad:new String[]{"a b\\nb a\\n","a missing\\n","a ../escape\\n","a\\na\\n"}){
   boolean failed=false;try{SharedNativeLibraries.parse(new StringReader(bad));}catch(IOException expected){failed=true;}
   if(!failed)throw new AssertionError("invalid graph accepted: "+bad);
  }
  System.out.println("Java dependency order, missing node, cycle, path and duplicate checks passed");
 }
}''',encoding='utf-8')
        classes=output/'classes';classes.mkdir(exist_ok=True)
        commands=[[str(b.JAVA_HOME/'bin/javac.exe'),'--release','8','-cp',str(b.ANDROID_JAR),'-d',str(classes),*[str(x) for x in sources],str(harness)],
            [str(b.JAVA_HOME/'bin/java.exe'),'-cp',str(classes)+os.pathsep+str(b.ANDROID_JAR),'org.sims2.port.DependencyContract']]
        rows=[]
        for command in commands:
            proc=subprocess.run(command,capture_output=True,text=True);rows.append(dict(command=command,returncode=proc.returncode,stdout=proc.stdout,stderr=proc.stderr))
            self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
        self.assertEqual(actual.read_bytes(),before)
        (output/'result.json').write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':unittest.main()
