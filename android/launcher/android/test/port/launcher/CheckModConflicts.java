package port.launcher;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.FileTime;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Set;

/** Host checks for the mod conflict engine: builds DBPF packages itself (7.0/7.1/7.2 indexes,
 *  QFS streams, broken files) and walks every rule of the engine brief - load order, key rules
 *  and STR exceptions, the OBJD GUID rule, QFS decode, severity grading, names, the cache,
 *  fingerprints, save/load and cancellation, plus a 3000-package timing case. */
public final class CheckModConflicts {
    private static final int BCON = 0x42434F4E, BHAV = 0x42484156, GLOB = 0x474C4F42, IMG = 0x856DDBAC,
        OBJD = 0x4F424A44, STR = 0x53545223, TTAB = 0x54544142;

    public static void main(String[] args) throws Exception {
        File root = new File(args[0]);
        assert (root.mkdirs() || root.isDirectory()) : root;
        if (args.length > 1) { reviewCase(root, args[1]); return; }
        for (String name : new String[] {"compressed-guid", "damaged-partial", "unsigned-offset", "guid-self", "tail", "severity-cap"})
            reviewCase(dir(root, "review-" + name), name);

        // --- 1. key rule, adjacency, identical content, behaviour grading (spec 8.1, 8.4).
        File base = dir(root, "base");
        File cache = new File(root, "cache.bin");
        byte[] shared = content64("Shared STR");
        pkg(base, "a.package", 2, ar(STR, BHAV), ar(1, 1), ar(100, 200), null, bb(shared, blob("behaviour a")));
        pkg(base, "b.package", 2, ar(STR, BHAV), ar(1, 1), ar(100, 200), null, bb(shared, blob("behaviour b")));
        pkg(base, "c.package", 2, ar(STR, BHAV), ar(1, 1), ar(100, 200), null, bb(shared, blob("behaviour c")));
        ModConflicts.Report r = ModConflicts.scan(base, cache, null);
        assert r.packages == 3 && r.bad.isEmpty() : r.packages;
        assert r.pairs.size() == 2 : r.pairs.size();
        ModConflicts.Pair ab = pair(r, "a.package", "b.package"), bc = pair(r, "b.package", "c.package");
        assert pair(r, "a.package", "c.package") == null : "Only adjacent files pair up";
        assert ab != null && bc != null;
        assert ab.details.size() == 2 && ab.total == 2 : ab.total;
        assert detail(ab, BHAV) != null && detail(ab, STR) != null;
        assert detail(ab, BHAV).same == false : "Different BHAV bytes are not same";
        assert detail(ab, STR).same : "Identical STR bytes are still a conflict, graded same";
        assert ab.severity == ModConflicts.BEHAVIOUR : "BHAV content differs";
        assert bc.severity == ModConflicts.BEHAVIOUR;
        assert ModConflicts.text(r, null).contains("a.package <-> b.package");
        System.out.println("PASS key rule, adjacent pairs, identical content, behaviour severity");

        // --- 2. display order is case-insensitive (spec 8.2).
        File order = dir(root, "order");
        pkg(order, "Bbbb.package", 2, ar(IMG), ar(2), ar(1), null, bb(content64("Bbbb")));
        pkg(order, "aaa.package", 2, ar(IMG), ar(2), ar(1), null, bb(content64("aaa")));
        pkg(order, "zzz.package", 2, ar(IMG), ar(2), ar(1), null, bb(content64("zzz")));
        r = ModConflicts.scan(order, new File(root, "cache-order.bin"), null);
        assert r.pairs.size() == 2;
        assert pair(r, "aaa.package", "Bbbb.package") != null : "aaa sorts before Bbbb";
        assert pair(r, "Bbbb.package", "zzz.package") != null : "Bbbb sorts before zzz";
        assert pair(r, "aaa.package", "zzz.package") == null;
        System.out.println("PASS case-insensitive display order aaa < Bbbb < zzz");

        // --- 3. severity grading, pair sort, duplicate and byte-identical files.
        File grade = dir(root, "grade");
        pkg(grade, "bh1.package", 2, ar(BHAV), ar(3), ar(1), null, bb(blob("bhav one")));
        pkg(grade, "bh2.package", 2, ar(BHAV), ar(3), ar(1), null, bb(blob("bhav two")));
        pkg(grade, "co1.package", 2, ar(IMG), ar(3), ar(2), null, bb(content64("co one")));
        pkg(grade, "co2.package", 2, ar(IMG), ar(3), ar(2), null, bb(content64("co two")));
        pkg(grade, "du1.package", 2, ar(IMG), ar(3), ar(3), null, bb(content64("twin")));
        pkg(grade, "du2.package", 2, ar(IMG, BCON), ar(3, 3), ar(3, 3), null, bb(content64("twin"), blob("extra")));
        pkg(grade, "dz1.package", 2, ar(TTAB), ar(3), ar(4), null, bb(blob("ttab same")));
        pkg(grade, "dz2.package", 2, ar(TTAB), ar(3), ar(4), null, bb(blob("ttab same")));
        pkg(grade, "sf1.package", 2, ar(IMG), ar(3), ar(5), null, bb(content64("twin")));
        pkg(grade, "sf2.package", 2, ar(IMG), ar(3), ar(5), null, bb(content64("twin")));
        r = ModConflicts.scan(grade, new File(root, "cache-grade.bin"), null);
        assert r.pairs.size() == 5 : r.pairs.size();
        assert r.pairs.get(0).severity == ModConflicts.BEHAVIOUR : "severity sorts first";
        assert r.pairs.get(0).earlier.equals("bh1.package");
        assert r.pairs.get(1).severity == ModConflicts.COSMETIC : r.pairs.get(1).severity;
        ModConflicts.Pair du = pair(r, "du1.package", "du2.package"), dz = pair(r, "dz1.package", "dz2.package"),
            sf = pair(r, "sf1.package", "sf2.package");
        assert du.severity == ModConflicts.DUPLICATE && !du.sameFile : "du2 has one extra resource";
        assert dz.severity == ModConflicts.DUPLICATE : "equal TTAB bytes beat the behaviour type";
        assert sf.severity == ModConflicts.DUPLICATE && sf.sameFile : "byte-identical files";
        assert r.pairs.get(2).earlier.equals("du1.package") && r.pairs.get(3).earlier.equals("dz1.package")
            && r.pairs.get(4).earlier.equals("sf1.package") : "equal severity sorts by name: du < dz < sf";
        System.out.println("PASS severity grading, duplicate pairs, byte-identical detection, pair sort");

        // --- 4. detail cap at 200 with a true total.
        File cap = dir(root, "cap");
        int[] manyT = new int[201], manyG = new int[201], manyI = new int[201];
        byte[][] blobs1 = new byte[201][], blobs2 = new byte[201][];
        for (int k = 0; k < 201; k++) {
            manyT[k] = IMG; manyG[k] = 100 + k; manyI[k] = 77;
            blobs1[k] = blob("one " + k); blobs2[k] = blob("two " + k);
        }
        pkg(cap, "many1.package", 2, manyT, manyG, manyI, null, blobs1);
        pkg(cap, "many2.package", 2, manyT, manyG, manyI, null, blobs2);
        r = ModConflicts.scan(cap, new File(root, "cache-cap.bin"), null);
        assert r.pairs.size() == 1;
        assert r.pairs.get(0).details.size() == 200 && r.pairs.get(0).total == 201
            : r.pairs.get(0).details.size() + "/" + r.pairs.get(0).total;
        System.out.println("PASS detail cap 200 with true total");

        // --- 5. duplicate key inside one file: the first one counts (spec 8.7).
        File dupFirst = dir(root, "dupfirst");
        pkg(dupFirst, "dupA.package", 2, ar(IMG, IMG), ar(4, 4), ar(1, 1), null, bb(content64("first blob"), content64("second blob")));
        pkg(dupFirst, "dupB.package", 2, ar(IMG), ar(4), ar(1), null, bb(content64("first blob")));
        r = ModConflicts.scan(dupFirst, new File(root, "cache-dup.bin"), null);
        assert r.pairs.size() == 1;
        assert detail(r.pairs.get(0), IMG).same : "first index entry wins, so contents match";
        System.out.println("PASS duplicate key in one index: first entry counts");

        // --- 6. STR exceptions are always applied (spec 8.9).
        File strX = dir(root, "strx");
        int[] st = {STR, STR, STR, STR}, sg = {0x1C0532FA, 1, 0x7FC078F3, 0x7FC078F3}, si = {0x7B, 0xFF648785, 1, 2};
        pkg(strX, "s1.package", 2, st, sg, si, null, new byte[][] {content64("a"), content64("b"), content64("c"), content64("d")});
        pkg(strX, "s2.package", 2, st, sg, si, null, new byte[][] {content64("a"), content64("b"), content64("c"), content64("d")});
        r = ModConflicts.scan(strX, new File(root, "cache-strx.bin"), null);
        assert r.pairs.size() == 1 : r.pairs.size();
        ModConflicts.Detail kept = r.pairs.get(0).details.get(0);
        assert kept.type == STR && kept.group == 0x7FC078F3 && kept.instance == 2 : "only the plain STR survives";
        System.out.println("PASS STR exceptions 0x7B, 0xFF648785 and group 0x7FC078F3 instance 1");

        // --- 7. local group ignored by the resource rule, still in the GUID rule (spec 8.10).
        File local = dir(root, "local");
        pkg(local, "l1.package", 2, ar(IMG, OBJD), ar(0xFFFFFFFF, 0xFFFFFFFF), ar(50, 60), null,
            bb(content64("texture"), named("local objd", 0x0BADC0DE, 1)));
        pkg(local, "l2.package", 2, ar(IMG, OBJD), ar(0xFFFFFFFF, 0xFFFFFFFF), ar(50, 60), null,
            bb(content64("texture"), named("local objd", 0x0BADC0DE, 2)));
        r = ModConflicts.scan(local, new File(root, "cache-local.bin"), null);
        assert r.pairs.size() == 1 : r.pairs.size();
        ModConflicts.Detail guidOnly = r.pairs.get(0).details.get(0);
        assert guidOnly.type == OBJD && guidOnly.guid && guidOnly.guidValue == 0x0BADC0DE
            : "local OBJD clashes by GUID, local IMG does not clash at all";
        System.out.println("PASS group 0xFFFFFFFF: resource rule skips, GUID rule includes");

        // --- 8. GUID rule: cross-key clash, adjacency over three files, GUID 0 ignored,
        //        no extra detail when the same OBJD key already conflicts (spec 8.6).
        File guids = dir(root, "guids");
        pkg(guids, "gA.package", 2, ar(OBJD, OBJD), ar(0x11, 0x99), ar(0x22, 0xAA), null,
            bb(named("ObjA", 0x12345678, 1), named("zero guid", 0, 1)));
        pkg(guids, "gB.package", 2, ar(OBJD, OBJD), ar(0x55, 0x9B), ar(0x66, 0xAC), null,
            bb(named("ObjB", 0x12345678, 2), named("zero guid", 0, 2)));
        pkg(guids, "gC.package", 2, ar(OBJD), ar(0x77), ar(0x88), null, bb(named("ObjC", 0x12345678, 3)));
        pkg(guids, "gD.package", 2, ar(OBJD), ar(0x77), ar(0x88), null, bb(named("ObjC", 0x12345678, 4)));
        r = ModConflicts.scan(guids, new File(root, "cache-guids.bin"), null);
        assert r.pairs.size() == 3 : r.pairs.size();
        ModConflicts.Pair abGuid = pair(r, "gA.package", "gB.package"), bcGuid = pair(r, "gB.package", "gC.package"),
            cdGuid = pair(r, "gC.package", "gD.package");
        assert abGuid != null && bcGuid != null && cdGuid != null;
        assert abGuid.details.size() == 1 && abGuid.details.get(0).guid && abGuid.details.get(0).guidValue == 0x12345678;
        assert abGuid.details.get(0).name.equals("ObjA") : "GUID detail names the earlier OBJD";
        assert bcGuid.details.get(0).guid && bcGuid.details.get(0).name.equals("ObjB");
        assert cdGuid.details.size() == 1 && cdGuid.total == 1 && cdGuid.details.get(0).guid
            : "resource clash and GUID clash on one OBJD key are one merged detail";
        System.out.println("PASS GUID rule across keys, adjacency, zero GUID ignored, merged detail");

        // --- 9. index versions 7.0/7.1/7.2 and the resource-id part of the key (spec 8.14).
        File versions = dir(root, "versions");
        byte[] same = content64("same bytes");
        pkg(versions, "v0.package", 0, ar(IMG), ar(2), ar(9), null, bb(same));
        pkg(versions, "v1.package", 1, ar(IMG), ar(2), ar(9), null, bb(same));
        pkg(versions, "v2r0.package", 2, ar(IMG), ar(2), ar(9), ar(0), bb(same));
        pkg(versions, "v2r5.package", 2, ar(IMG), ar(2), ar(9), ar(5), bb(same));
        r = ModConflicts.scan(versions, new File(root, "cache-versions.bin"), null);
        assert r.pairs.size() == 2 : r.pairs.size();
        assert pair(r, "v0.package", "v1.package") != null : "7.0 vs 7.1";
        assert pair(r, "v1.package", "v2r0.package") != null : "7.1 vs 7.2 with resource id 0";
        assert pair(r, "v2r0.package", "v2r5.package") == null : "resource id 5 is a different key";
        System.out.println("PASS index versions 7.0, 7.1, 7.2 and resource id in the key");

        // --- 10. QFS streams: literal-only stream, 2/3/4-byte commands, broken stream.
        File comp = dir(root, "comp");
        byte[] objd128 = named("compressedobjd", 0x0BADF00D, 7);
        pkg(comp, "c1.package", 2, ar(OBJD), ar(5), ar(6), null, bb(qfsPlain(objd128)));
        pkg(comp, "c2.package", 2, ar(OBJD), ar(5), ar(6), null, bb(objd128));
        pkg(comp, "c3.package", 2, ar(OBJD), ar(5), ar(7), null, bb(qfsCopy12()));
        pkg(comp, "c4.package", 2, ar(OBJD), ar(5), ar(7), null, bb(blob("abcdabcdabcd")));
        pkg(comp, "c5.package", 2, ar(IMG), ar(5), ar(8), null, bb(qfsCopy9()));
        pkg(comp, "c6.package", 2, ar(IMG), ar(5), ar(8), null, bb(blob("abcabcXXX")));
        pkg(comp, "c7.package", 2, ar(IMG), ar(5), ar(9), null, bb(qfsCopy200()));
        pkg(comp, "c8.package", 2, ar(IMG), ar(5), ar(9), null, bb(fill((byte)'x', 200)));
        pkg(comp, "c9.package", 2, ar(IMG), ar(5), ar(10), null, bb(fakeQfs()));
        pkg(comp, "c10.package", 2, ar(IMG), ar(5), ar(10), null, bb(blob("other bytes")));
        r = ModConflicts.scan(comp, new File(root, "cache-comp.bin"), null);
        assert r.pairs.size() == 5 : r.pairs.size();
        ModConflicts.Pair p = pair(r, "c1.package", "c2.package");
        assert p.severity == ModConflicts.DUPLICATE && detail(p, OBJD).same : "literal-only QFS decodes";
        assert detail(p, OBJD).name.equals("compressedobjd") : "name read through QFS";
        assert pair(r, "c3.package", "c4.package").severity == ModConflicts.DUPLICATE : "3-byte command decodes";
        p = pair(r, "c5.package", "c6.package");
        assert p.severity == ModConflicts.COSMETIC && detail(p, IMG).same == false : "2-byte command, different content";
        assert pair(r, "c7.package", "c8.package").severity == ModConflicts.DUPLICATE : "4-byte command decodes";
        assert pair(r, "c10.package", "c9.package").severity == ModConflicts.COSMETIC : "broken QFS falls back to raw bytes";
        System.out.println("PASS QFS literal stream, 2/3/4-byte commands, broken stream fallback");

        // --- 11. names: earlier file wins, control bytes and terminator, 64-byte cap (spec 8.15).
        File names = dir(root, "names");
        pkg(names, "n1.package", 2, ar(IMG, IMG), ar(3, 3), ar(1, 2), null, bb(content64("Name From A"), ctrlName()));
        pkg(names, "n2.package", 2, ar(IMG, IMG), ar(3, 3), ar(1, 2), null, bb(content64("Name From B"), blob("lost")));
        pkg(names, "n3.package", 2, ar(IMG), ar(3), ar(3), null, bb(fill((byte)'x', 96)));
        pkg(names, "n4.package", 2, ar(IMG), ar(3), ar(3), null, bb(blob("never read")));
        r = ModConflicts.scan(names, new File(root, "cache-names.bin"), null);
        assert r.pairs.size() == 2 : r.pairs.size();
        ModConflicts.Pair p1 = pair(r, "n1.package", "n2.package"), p2 = pair(r, "n3.package", "n4.package");
        assert detail(p1, IMG).name.equals("Name From A") : detail(p1, IMG).name;
        ModConflicts.Detail ctrl = detailAt(p1, 2);
        assert ctrl.name.equals("Ok") : ctrl.name;
        assert detail(p2, IMG).name.length() == 64 : detail(p2, IMG).name.length();
        System.out.println("PASS names: earlier file, control bytes skipped, zero-terminated, 64-byte cap");

        // --- 12. broken packages become Bad entries, never exceptions (spec 8.12).
        File broken = dir(root, "broken");
        File cacheBroken = new File(root, "cache-broken.bin");
        write(new File(broken, "empty.package"), new byte[0]);
        write(new File(broken, "short.package"), blob("DBPF"));
        write(new File(broken, "magic.package"), new byte[96]);
        byte[] hugeCount = dbpf(2, ar(IMG), ar(1), ar(1), null, bb(content64("z")));
        put(hugeCount, 36, 0x7fffffff);
        write(new File(broken, "count.package"), hugeCount);
        byte[] wrongSize = dbpf(2, ar(IMG, IMG), ar(1, 1), ar(1, 1), null, bb(content64("z"), content64("z")));
        put(wrongSize, 44, 24);
        write(new File(broken, "mismatch.package"), wrongSize);
        byte[] truncated = dbpf(2, ar(IMG), ar(1), ar(1), null, bb(content64("cut")));
        write(new File(broken, "truncated.package"), Arrays.copyOf(truncated, truncated.length - 10));
        byte[] outside = dbpf(2, ar(IMG), ar(1), ar(1), null, bb(content64("out")));
        put(outside, outside.length - 8, 0x7ffffff0);
        write(new File(broken, "outside.package"), outside);
        pkg(broken, "good1.package", 2, ar(IMG), ar(6), ar(1), null, bb(content64("good one")));
        pkg(broken, "good2.package", 2, ar(IMG), ar(6), ar(1), null, bb(content64("good two")));
        r = ModConflicts.scan(broken, cacheBroken, null);
        assert r.packages == 9 : r.packages;
        assert r.bad.size() == 7 : r.bad.size();
        assert bad(r, "empty.package").equals("size 0");
        assert bad(r, "short.package").equals("truncated header");
        assert bad(r, "magic.package").equals("not DBPF");
        assert bad(r, "count.package").equals("index out of bounds");
        assert bad(r, "mismatch.package").equals("index size mismatch");
        assert bad(r, "truncated.package").equals("index out of bounds");
        assert bad(r, "outside.package").equals("entry out of bounds");
        assert pair(r, "good1.package", "good2.package") != null : "healthy packages still conflict";
        System.out.println("PASS broken packages: empty, short, magic, huge count, size mismatch, truncated, outside");

        // --- 13. hidden names are skipped.
        File hidden = dir(root, "hidden");
        pkg(hidden, "visible.package", 2, ar(IMG), ar(7), ar(1), null, bb(content64("visible")));
        pkg(hidden, ".hidden.package", 2, ar(IMG), ar(7), ar(1), null, bb(content64("hidden")));
        File hiddenDir = dir(hidden, ".cache");
        pkg(hiddenDir, "inner.package", 2, ar(IMG), ar(7), ar(1), null, bb(content64("inner")));
        r = ModConflicts.scan(hidden, new File(root, "cache-hidden.bin"), null);
        assert r.packages == 1 && r.pairs.isEmpty() : r.packages;
        System.out.println("PASS dot names and dot folders skipped");

        // --- 14. depth limit: 32 levels found, 33 not.
        File deepRoot = dir(root, "deepcheck"), deep1 = deepRoot, deep2 = deepRoot;
        for (int k = 1; k <= 31; k++) deep1 = dir(deep1, "d1-" + k);
        for (int k = 1; k <= 32; k++) deep2 = dir(deep2, "d2-" + k);
        pkg(deep1, "deep.package", 2, ar(IMG), ar(8), ar(1), null, bb(content64("deep")));
        pkg(deep2, "deeper.package", 2, ar(IMG), ar(8), ar(1), null, bb(content64("deeper")));
        r = ModConflicts.scan(deepRoot, new File(root, "cache-deep.bin"), null);
        assert r.packages == 1 : "depth 32 found, depth 33 skipped: " + r.packages;
        assert r.pairs.isEmpty();
        System.out.println("PASS depth limit 32");

        // --- 15. Cyrillic file and folder names.
        File cyr = dir(root, "\u043F\u0430\u043F\u043A\u0430");
        pkg(cyr, "\u043C\u043E\u0434 1.package", 2, ar(IMG), ar(9), ar(1), null, bb(content64("one")));
        pkg(cyr, "\u043C\u043E\u0434 2.package", 2, ar(IMG), ar(9), ar(1), null, bb(content64("two")));
        r = ModConflicts.scan(cyr, new File(root, "cache-cyr.bin"), null);
        assert r.packages == 2 : r.packages;
        assert pair(r, "\u043C\u043E\u0434 1.package", "\u043C\u043E\u0434 2.package") != null;
        System.out.println("PASS Cyrillic file names");

        // --- 16. cache: unchanged packages stay closed, changed ones re-read, damage ignored.
        File cacheDir = dir(root, "cachecheck");
        File downloads = dir(cacheDir, "Downloads");
        File cacheFile = new File(cacheDir, "cache.bin");
        File k1 = pkg(downloads, "k1.package", 2, ar(IMG), ar(10), ar(1), null, bb(content64("k1")));
        File k2 = pkg(downloads, "k2.package", 2, ar(IMG), ar(10), ar(2), null, bb(content64("k2")));
        pkg(downloads, "k3.package", 2, ar(IMG), ar(10), ar(3), null, bb(content64("k3")));
        ModConflicts.opens = 0;
        r = ModConflicts.scan(downloads, cacheFile, null);
        assert r.packages == 3 && r.pairs.isEmpty();
        int first = ModConflicts.opens;
        assert first == 3 : "every package opened once: " + first;
        assert cacheFile.isFile() && cacheFile.length() > 0;
        ModConflicts.opens = 0;
        r = ModConflicts.scan(downloads, cacheFile, null);
        assert ModConflicts.opens == 0 : "second scan opens nothing: " + ModConflicts.opens;
        assert r.packages == 3;
        byte[] k2bytes = Files.readAllBytes(k2.toPath());
        k2bytes[100] ^= 0xFF;                                 // same length, new content
        Files.write(k2.toPath(), k2bytes);
        Files.setLastModifiedTime(k2.toPath(), FileTime.fromMillis(System.currentTimeMillis() + 60000));
        ModConflicts.opens = 0;
        r = ModConflicts.scan(downloads, cacheFile, null);
        assert ModConflicts.opens >= 1 : "changed file re-read";
        assert r.packages == 3;
        Files.write(cacheFile.toPath(), blob("damaged cache bytes"));
        ModConflicts.opens = 0;
        r = ModConflicts.scan(downloads, cacheFile, null);
        assert ModConflicts.opens == 3 : "damaged cache ignored: " + ModConflicts.opens;
        assert r.packages == 3 && r.bad.isEmpty();
        System.out.println("PASS cache reuse, changed file re-read, damaged cache ignored");

        // --- 17. fingerprints: empty, add, remove, rename, same-size rewrite with new mtime.
        File fp = dir(root, "fp");
        assert ModConflicts.fingerprint(fp, null).equals("") : "no packages, no fingerprint";
        File one = pkg(fp, "one.package", 2, ar(IMG), ar(11), ar(1), null, bb(content64("one")));
        String f1 = ModConflicts.fingerprint(fp, null);
        assert f1.length() == 64 : f1;
        assert ModConflicts.fingerprint(fp, null).equals(f1) : "stable without changes";
        File two = pkg(fp, "two.package", 2, ar(IMG), ar(11), ar(2), null, bb(content64("two")));
        String f2 = ModConflicts.fingerprint(fp, null);
        assert !f2.equals(f1) : "add changes the fingerprint";
        assert ModConflicts.scan(fp, new File(root, "cache-fp.bin"), null).fingerprint.equals(f2)
            : "scan and fingerprint agree";
        Files.delete(two.toPath());
        assert ModConflicts.fingerprint(fp, null).equals(f1) : "remove restores";
        File renamed = new File(fp, "renamed.package");
        Files.move(one.toPath(), renamed.toPath(), StandardCopyOption.REPLACE_EXISTING);
        assert !ModConflicts.fingerprint(fp, null).equals(f1) : "rename changes the fingerprint";
        byte[] body = dbpf(2, ar(IMG), ar(11), ar(1), null, bb(content64("other")));
        assert body.length == Files.size(renamed.toPath()) : "test must rewrite the same size";
        Files.write(renamed.toPath(), body);
        Files.setLastModifiedTime(renamed.toPath(), FileTime.fromMillis(System.currentTimeMillis() + 120000));
        String f3 = ModConflicts.fingerprint(fp, null);
        Files.setLastModifiedTime(renamed.toPath(), FileTime.fromMillis(System.currentTimeMillis() + 240000));
        assert !ModConflicts.fingerprint(fp, null).equals(f3) : "same-size rewrite with new mtime changes";
        System.out.println("PASS fingerprint: empty, add, remove, rename, same-size rewrite");

        // --- 18. save/load round trip and damaged reports.
        File report = new File(root, "report.bin");
        ModConflicts.Report saved = ModConflicts.scan(broken, cacheBroken, null);
        ModConflicts.save(saved, report);
        ModConflicts.Report back = ModConflicts.load(report);
        assert back != null;
        assert back.finished == saved.finished && back.tookMs == saved.tookMs && back.packages == saved.packages
            && back.fingerprint.equals(saved.fingerprint);
        assert back.bad.size() == saved.bad.size() && back.pairs.size() == saved.pairs.size();
        for (int i = 0; i < saved.pairs.size(); i++) {
            ModConflicts.Pair a = saved.pairs.get(i), b = back.pairs.get(i);
            assert a.earlier.equals(b.earlier) && a.later.equals(b.later) && a.severity == b.severity
                && a.sameFile == b.sameFile && a.total == b.total && a.details.size() == b.details.size();
            for (int k = 0; k < a.details.size(); k++) {
                ModConflicts.Detail x = a.details.get(k), y = b.details.get(k);
                assert x.type == y.type && x.group == y.group && x.instance == y.instance && x.resource == y.resource
                    && x.guid == y.guid && x.guidValue == y.guidValue && x.same == y.same && x.name.equals(y.name);
            }
        }
        assert ModConflicts.load(new File(root, "missing.bin")) == null : "missing report";
        write(new File(root, "damaged.bin"), blob("S2MR garbage not a report"));
        assert ModConflicts.load(new File(root, "damaged.bin")) == null : "garbage report";
        byte[] cutReport = Arrays.copyOf(Files.readAllBytes(report.toPath()), (int)Files.size(report.toPath()) - 5);
        write(new File(root, "cut.bin"), cutReport);
        assert ModConflicts.load(new File(root, "cut.bin")) == null : "truncated report";
        byte[] version = Files.readAllBytes(report.toPath());
        version[7] ^= 0xFF;
        write(new File(root, "version.bin"), version);
        assert ModConflicts.load(new File(root, "version.bin")) == null : "other format version";
        System.out.println("PASS save/load round trip, missing, damaged, truncated, wrong version");

        // --- 19. text() and the ignore list.
        ModConflicts.Report textReport = ModConflicts.scan(grade, new File(root, "cache-text.bin"), null);
        Set<String> ignored = new HashSet<>();
        ignored.add(ModConflicts.pairKey(textReport.pairs.get(0)));
        String everything = ModConflicts.text(textReport, null);
        String filtered = ModConflicts.text(textReport, ignored);
        assert everything.contains(textReport.pairs.get(0).earlier + " <-> " + textReport.pairs.get(0).later);
        assert !filtered.contains(textReport.pairs.get(0).earlier + " <-> " + textReport.pairs.get(0).later) : "ignored pair hidden";
        assert filtered.contains(textReport.pairs.get(1).earlier + " <-> " + textReport.pairs.get(1).later);
        assert !everything.contains("good1.package: ");
        String withBad = ModConflicts.text(saved, null);
        assert withBad.contains("count.package: index out of bounds") : "bad entries listed";
        String guidText = ModConflicts.text(ModConflicts.scan(guids, new File(root, "cache-text2.bin"), null), null);
        assert guidText.contains("OBJD") && guidText.contains("[guid 0x12345678]") && guidText.contains("(group 0x");
        assert ModConflicts.pairKey(textReport.pairs.get(0)).equals(
            textReport.pairs.get(0).earlier.toLowerCase(java.util.Locale.ROOT) + "\n" + textReport.pairs.get(0).later.toLowerCase(java.util.Locale.ROOT));
        assert ModConflicts.typeName(OBJD).equals("OBJD") && ModConflicts.typeName(STR).equals("STR#")
            && ModConflicts.typeName(0).equals("UI") && ModConflicts.typeName(0x12345678).equals("12345678");
        System.out.println("PASS report text, ignore list, pairKey, typeName");

        // --- 20. empty folder and missing folder.
        File empty = dir(root, "empty");
        r = ModConflicts.scan(empty, new File(root, "cache-empty.bin"), null);
        assert r.packages == 0 && r.pairs.isEmpty() && r.bad.isEmpty() && r.fingerprint.equals("");
        r = ModConflicts.scan(new File(root, "does-not-exist"), new File(root, "cache-none.bin"), null);
        assert r.packages == 0 && r.fingerprint.equals("") : "missing downloads folder is empty, not an error";
        System.out.println("PASS empty and missing downloads folders");

        // --- 21. cancel during parsing, during pair analysis, and in fingerprint.
        try {
            ModConflicts.scan(order, new File(root, "cache-cancel1.bin"), new Cancel().after(2));
            assert false : "cancel during parsing";
        } catch (ModConflicts.Cancelled expected) { }
        try {
            ModConflicts.scan(grade, new File(root, "cache-cancel2.bin"), new Cancel().after(10));
            assert false : "cancel during pair analysis";
        } catch (ModConflicts.Cancelled expected) { }
        try {
            ModConflicts.fingerprint(fp, new Cancel().after(0));
            assert false : "cancel in fingerprint";
        } catch (ModConflicts.Cancelled expected) { }
        System.out.println("PASS cancel while parsing, while grading and in fingerprint");

        // --- 22. speed: 3000 small packages, timed, no hard limit.
        File speed = dir(root, "speed");
        byte[][] speedBlobs = new byte[2][];
        for (int k = 0; k < 3000; k++) {
            speedBlobs[0] = content64("speed texture " + k);
            speedBlobs[1] = blob("speed strings " + k);
            pkg(speed, "mod" + k + ".package", 2, ar(IMG, STR), ar(0x12340000, 0x12350000), ar(k, k), null, speedBlobs);
        }
        long t0 = System.currentTimeMillis();
        String speedFp = ModConflicts.fingerprint(speed, null);
        long t1 = System.currentTimeMillis();
        ModConflicts.Report rs = ModConflicts.scan(speed, new File(root, "cache-speed.bin"), null);
        long t2 = System.currentTimeMillis();
        ModConflicts.Report rs2 = ModConflicts.scan(speed, new File(root, "cache-speed.bin"), null);
        long t3 = System.currentTimeMillis();
        assert speedFp.length() == 64;
        assert rs.packages == 3000 && rs.pairs.isEmpty() && rs.bad.isEmpty() : rs.packages;
        assert rs2.packages == 3000 && rs2.pairs.isEmpty();
        System.out.println("PASS speed: 3000 packages, fingerprint " + (t1 - t0) + " ms, scan " + (t2 - t1)
            + " ms, cached scan " + (t3 - t2) + " ms");

        System.out.println("PASS mod conflict engine: load order, keys and exceptions, GUID rule, severity and duplicates,"
            + " names, QFS decode, broken packages, depth and hidden names, Cyrillic names, cache reuse, fingerprint,"
            + " save/load, cancel and 3000-package speed");
    }

    private static void reviewCase(File root, String name) throws Exception {
        root.mkdirs();
        File cache = new File(root, "cache.bin"), downloads = dir(root, "Downloads");
        ModConflicts.Report r;
        switch (name) {
        case "compressed-guid":
            pkg(downloads, "a.package", 2, ar(OBJD), ar(1), ar(1), null, bb(qfsPlain(named("Compressed", 0x12345678, 1))));
            pkg(downloads, "b.package", 2, ar(OBJD), ar(2), ar(2), null, bb(named("Plain", 0x12345678, 2)));
            // This compressed OBJD stores fewer than 96 bytes but expands past the GUID.
            pkg(downloads, "c.package", 2, ar(OBJD), ar(3), ar(3), null, bb(qfsCopy200()));
            pkg(downloads, "d.package", 2, ar(OBJD), ar(4), ar(4), null, bb(named("Small packed twin", 0x78787878, 2)));
            r = ModConflicts.scan(downloads, cache, null);
            assert r.pairs.size() == 2 && r.pairs.stream().allMatch(pair -> pair.details.get(0).guid)
                : "compressed GUID with distinct keys, including stored size below 96 bytes";
            break;
        case "damaged-partial": {
            byte[] broken = dbpf(2, ar(OBJD, IMG), ar(1, 1), ar(1, 2), null,
                bb(named("partial", 123, 1), blob("bad")));
            put(broken, broken.length - 8, 0x7ffffff0);
            write(new File(downloads, "a.package"), broken);
            pkg(downloads, "b.package", 2, ar(OBJD), ar(1), ar(1), null, bb(named("valid", 123, 2)));
            r = ModConflicts.scan(downloads, cache, null);
            assert r.bad.size() == 1 && r.pairs.isEmpty() : "bad file cannot also conflict by key or GUID";
            break;
        }
        case "unsigned-offset": {
            byte[] data = dbpf(2, ar(IMG), ar(1), ar(1), null, bb(blob("data")));
            byte[] index = Arrays.copyOfRange(data, data.length - 24, data.length);
            long off = 0x80000020L;
            put(data, 40, 96); put(index, 16, (int)off);
            File sparse = new File(downloads, "a.package");
            try (java.io.RandomAccessFile out = openSparse(sparse)) {
                out.write(data, 0, 96); out.write(index); out.seek(off); out.write(blob("data"));
            }
            pkg(downloads, "b.package", 2, ar(IMG), ar(1), ar(1), null, bb(blob("diff")));
            // A second sparse package exercises unsigned lengths separately from unsigned offsets.
            long bigSize = 0x80000020L;
            put(index, 4, 2); put(index, 16, 120); put(index, 20, (int)bigSize);
            try (java.io.RandomAccessFile out = openSparse(new File(downloads, "c.package"))) {
                out.write(data, 0, 96); out.write(index); out.write(blob("data")); out.setLength(120 + bigSize);
            }
            pkg(downloads, "d.package", 2, ar(IMG), ar(2), ar(1), null, bb(blob("diff")));
            for (int pass = 0; pass < 2; pass++) {
                r = ModConflicts.scan(downloads, cache, null);
                assert r.bad.isEmpty() && r.pairs.size() == 2 && r.pairs.stream().allMatch(pair -> pair.severity == ModConflicts.COSMETIC)
                    : "unsigned offset and length, including cache round trip";
            }
            break;
        }
        case "guid-self":
            pkg(downloads, "a.package", 2, ar(OBJD, OBJD), ar(1, 2), ar(1, 2), null,
                bb(named("one", 123, 1), named("two", 123, 2)));
            r = ModConflicts.scan(downloads, cache, null);
            assert r.pairs.isEmpty() : "a GUID repeated in one file is not a pair";
            pkg(downloads, "b.package", 2, ar(OBJD, OBJD), ar(3, 4), ar(3, 4), null,
                bb(named("three", 123, 3), named("four", 123, 4)));
            r = ModConflicts.scan(downloads, cache, null);
            assert r.pairs.size() == 1 && r.pairs.get(0).total == 1 : "GUIDs deduplicated per file";
            break;
        case "tail": {
            byte[] a = new byte[(16 << 20) + 32], b = new byte[a.length]; b[b.length - 1] = 1;
            pkg(downloads, "a.package", 2, ar(IMG), ar(1), ar(1), null, bb(a));
            pkg(downloads, "b.package", 2, ar(IMG), ar(1), ar(1), null, bb(b));
            a = b = null;
            r = ModConflicts.scan(downloads, cache, null);
            assert r.pairs.get(0).severity == ModConflicts.COSMETIC && !r.pairs.get(0).details.get(0).same
                : "different tails beyond 16 MiB are not duplicate content";
            break;
        }
        case "severity-cap": {
            int n = 4097;
            int[] t = new int[n], g = new int[n], i = new int[n];
            byte[][] a = new byte[n][], b = new byte[n][];
            // Enough UI rows fill the display cap in the first partition; BHAV stays undisplayed.
            for (int k = 0; k < n; k++) { t[k] = k == n - 1 ? BHAV : 0; g[k] = 1; i[k] = k; a[k] = blob("a"); b[k] = blob("b"); }
            pkg(downloads, "a.package", 2, t, g, i, null, a); pkg(downloads, "b.package", 2, t, g, i, null, b);
            r = ModConflicts.scan(downloads, cache, null);
            assert r.pairs.get(0).details.size() == 200 && r.pairs.get(0).total == n
                && r.pairs.get(0).severity == ModConflicts.BEHAVIOUR
                && r.pairs.get(0).details.stream().noneMatch(row -> row.type == BHAV) : "undisplayed behaviour still determines severity";
            break;
        }
        case "scale": case "scale-mixed": {
            boolean mixed = name.equals("scale-mixed");
            int n = 36000, entries = 64;
            int[] t = new int[entries], g = new int[entries], i = new int[entries];
            byte[][] b = new byte[entries][];
            Arrays.fill(t, IMG); Arrays.fill(g, 1); Arrays.fill(b, blob("data"));
            if (downloads.list().length != n) for (int k = 0; k < n; k++) {
                for (int e = 0; e < entries; e++) {
                    i[e] = k * entries + e;
                    if (mixed && e % 4 == 0) { t[e] = OBJD; b[e] = named("object", i[e] + 1, 0); }
                    else if (mixed) { t[e] = e % 4 == 1 ? BHAV : e % 4 == 2 ? STR : IMG; b[e] = blob("data"); }
                }
                pkg(downloads, "m" + k + ".package", 2, t, g, i, null, b);
            }
            java.util.concurrent.atomic.AtomicBoolean sampling = new java.util.concurrent.atomic.AtomicBoolean(true);
            java.util.concurrent.atomic.AtomicLong peak = new java.util.concurrent.atomic.AtomicLong();
            Thread sampler = new Thread(() -> {
                while (sampling.get()) {
                    long used = java.lang.management.ManagementFactory.getMemoryMXBean().getHeapMemoryUsage().getUsed();
                    peak.accumulateAndGet(used, Math::max);
                    try { Thread.sleep(2); } catch (InterruptedException stopped) { return; }
                }
            });
            sampler.setDaemon(true); sampler.start();
            long start = System.nanoTime();
            r = ModConflicts.scan(downloads, cache, null);
            long cold = (System.nanoTime() - start) / 1000000;
            assert r.packages == n && r.pairs.isEmpty() && r.bad.isEmpty();
            r = null; System.gc(); start = System.nanoTime();
            r = ModConflicts.scan(downloads, cache, null);
            long warm = (System.nanoTime() - start) / 1000000;
            assert r.packages == n && r.pairs.isEmpty() && r.bad.isEmpty();
            sampling.set(false); sampler.join();
            System.out.println("SCALE " + name + " 36000 packages x 64 resources: first=" + cold + " ms cached=" + warm
                + " ms sampled-peak-heap=" + (peak.get() / (1024 * 1024)) + " MiB max=" + (Runtime.getRuntime().maxMemory() / (1024 * 1024)) + " MiB");
            break;
        }
        default: throw new AssertionError(name);
        }
        System.out.println("PASS review " + name);
    }

    private static java.io.RandomAccessFile openSparse(File file) throws Exception {
        // Mark sparse before extending on NTFS: multi-GiB bounds fixtures allocate only a few blocks.
        write(file, new byte[0]);
        if (File.separatorChar == '\\') {
            Process process = new ProcessBuilder("fsutil", "sparse", "setflag", file.getPath()).redirectErrorStream(true).start();
            try (java.io.InputStream in = process.getInputStream()) { while (in.read() != -1) { } }
            assert process.waitFor() == 0 : "cannot mark sparse fixture";
        }
        return new java.io.RandomAccessFile(file, "rw");
    }

    // --- package writing and content helpers ---------------------------------------------

    private static final class Cancel implements ModConflicts.Progress {
        private int done, after = Integer.MAX_VALUE;
        Cancel after(int n) { after = n; return this; }
        @Override public boolean cancelled() { return done >= after; }
        @Override public void progress(int done, int total) { this.done = done; }
    }

    private static File dir(File parent, String name) {
        File d = new File(parent, name);
        assert (d.mkdirs() || d.isDirectory()) : d;
        return d;
    }

    private static void write(File f, byte[] b) throws IOException {
        FileOutputStream out = new FileOutputStream(f);
        out.write(b);
        out.close();
    }

    private static File pkg(File folder, String name, int indexMinor, int[] t, int[] g, int[] i, int[] rr, byte[][] blobs) throws IOException {
        File f = new File(folder, name);
        write(f, dbpf(indexMinor, t, g, i, rr, blobs));
        return f;
    }

    /** DBPF 1.x writer: indexMinor 0 -> 92-byte header and 20-byte index entries, 1/2 the
     *  96-byte header with the index minor field; duplicate keys pass through unchanged. */
    private static byte[] dbpf(int indexMinor, int[] t, int[] g, int[] i, int[] rr, byte[][] blobs) throws IOException {
        int n = t.length, entry = indexMinor >= 2 ? 24 : 20;
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        int[][] pos = new int[n][2];
        for (int k = 0; k < n; k++) {
            pos[k][0] = 96 + body.size();
            pos[k][1] = blobs[k].length;
            body.write(blobs[k]);
        }
        byte[] index = new byte[n * entry];
        for (int k = 0; k < n; k++) {
            put(index, k * entry, t[k]);
            put(index, k * entry + 4, g[k]);
            put(index, k * entry + 8, i[k]);
            if (entry == 24) {
                put(index, k * entry + 12, rr == null ? 0 : rr[k]);
                put(index, k * entry + 16, pos[k][0]);
                put(index, k * entry + 20, pos[k][1]);
            } else {
                put(index, k * entry + 12, pos[k][0]);
                put(index, k * entry + 16, pos[k][1]);
            }
        }
        byte[] h = new byte[96];
        h[0] = 'D'; h[1] = 'B'; h[2] = 'P'; h[3] = 'F';
        put(h, 4, 1);
        put(h, 8, indexMinor == 0 ? 0 : 1);
        put(h, 32, 7);
        put(h, 36, n);
        put(h, 40, 96 + body.size());
        put(h, 44, index.length);
        if (indexMinor >= 1) put(h, 60, indexMinor);
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        all.write(h);
        body.writeTo(all);
        all.write(index);
        return all.toByteArray();
    }

    /** Literal-only QFS stream: valid header and command stream, always larger than the input. */
    private static byte[] qfsPlain(byte[] data) throws IOException {
        ByteArrayOutputStream stream = new ByteArrayOutputStream();
        int i = 0;
        while (data.length - i >= 4) {
            int n = Math.min(112, (data.length - i) & ~3);
            stream.write(0xE0 + (n - 4) / 4);
            stream.write(data, i, n);
            i += n;
        }
        int rest = data.length - i;
        stream.write(0xFC + rest);
        stream.write(data, i, rest);
        byte[] commands = stream.toByteArray();
        byte[] out = new byte[9 + commands.length];
        put(out, 0, out.length);
        out[4] = 0x10;
        out[5] = (byte)0xFB;
        out[6] = (byte)(data.length >>> 16);
        out[7] = (byte)(data.length >>> 8);
        out[8] = (byte)data.length;
        System.arraycopy(commands, 0, out, 9, commands.length);
        return out;
    }

    /** Hand-made QFS stream "abcdabcdabcd": 4-byte plain run + 3-byte back-reference + stop. */
    private static byte[] qfsCopy12() {
        byte[] out = new byte[9 + 1 + 4 + 3 + 1];
        put(out, 0, out.length);
        out[4] = 0x10; out[5] = (byte)0xFB;
        out[6] = 0; out[7] = 0; out[8] = 12;
        int k = 9;
        out[k++] = (byte)0xE0;
        out[k++] = 'a'; out[k++] = 'b'; out[k++] = 'c'; out[k++] = 'd';
        out[k++] = (byte)0x84; out[k++] = 0x00; out[k++] = 0x03;
        out[k] = (byte)0xFC;
        return out;
    }

    /** Hand-made QFS stream "abcabcabc": 2-byte back-reference carrying 3 literals + stop run. */
    private static byte[] qfsCopy9() {
        byte[] out = new byte[9 + 2 + 3 + 1 + 3];
        put(out, 0, out.length);
        out[4] = 0x10; out[5] = (byte)0xFB;
        out[6] = 0; out[7] = 0; out[8] = 9;
        int k = 9;
        out[k++] = 0x03; out[k++] = 0x02;
        out[k++] = 'a'; out[k++] = 'b'; out[k++] = 'c';
        out[k++] = (byte)0xFF;
        out[k++] = 'a'; out[k++] = 'b'; out[k] = 'c';
        return out;
    }

    /** Hand-made QFS stream of 200 'x': plain run + 4-byte back-reference + stop. */
    private static byte[] qfsCopy200() {
        byte[] out = new byte[9 + 1 + 4 + 4 + 1];
        put(out, 0, out.length);
        out[4] = 0x10; out[5] = (byte)0xFB;
        out[6] = 0; out[7] = 0; out[8] = (byte)200;
        int k = 9;
        out[k++] = (byte)0xE0;
        out[k++] = 'x'; out[k++] = 'x'; out[k++] = 'x'; out[k++] = 'x';
        out[k++] = (byte)0xC0; out[k++] = 0x00; out[k++] = 0x03; out[k++] = (byte)191;
        out[k] = (byte)0xFC;
        return out;
    }

    /** Valid signature and sizes that do not fit: the engine must fall back to raw bytes. */
    private static byte[] fakeQfs() {
        byte[] out = new byte[16];
        put(out, 0, 100);
        out[4] = 0x10; out[5] = (byte)0xFB;
        out[6] = 0; out[7] = 0; out[8] = 90;
        return out;
    }

    private static byte[] content64(String name) {
        byte[] b = new byte[96];
        byte[] n = name.getBytes(StandardCharsets.UTF_8);
        System.arraycopy(n, 0, b, 0, Math.min(n.length, 64));
        return b;
    }

    /** OBJD-sized resource: 64-byte name, GUID at 0x5C, filler after 0x60. */
    private static byte[] named(String name, int guid, int fill) {
        byte[] b = new byte[128];
        byte[] n = name.getBytes(StandardCharsets.UTF_8);
        System.arraycopy(n, 0, b, 0, Math.min(n.length, 64));
        put(b, 0x5C, guid);
        for (int k = 0x60; k < b.length; k++) b[k] = (byte)fill;
        return b;
    }

    /** Resource whose first bytes are control characters, then "Ok", then a terminator. */
    private static byte[] ctrlName() {
        byte[] b = new byte[96];
        b[0] = 1; b[1] = 2; b[2] = 'O'; b[3] = 'k'; b[4] = 0; b[5] = 'x';
        return b;
    }

    private static byte[] blob(String text) { return text.getBytes(StandardCharsets.UTF_8); }

    private static byte[] fill(byte c, int n) { byte[] b = new byte[n]; java.util.Arrays.fill(b, c); return b; }

    private static int[] ar(int... v) { return v; }

    private static byte[][] bb(byte[]... v) { return v; }

    private static void put(byte[] b, int at, int v) {
        b[at] = (byte)v; b[at + 1] = (byte)(v >>> 8); b[at + 2] = (byte)(v >>> 16); b[at + 3] = (byte)(v >>> 24);
    }

    private static ModConflicts.Pair pair(ModConflicts.Report r, String earlier, String later) {
        for (ModConflicts.Pair p : r.pairs) if (p.earlier.equals(earlier) && p.later.equals(later)) return p;
        return null;
    }

    private static ModConflicts.Detail detail(ModConflicts.Pair p, int type) {
        for (ModConflicts.Detail d : p.details) if (d.type == type) return d;
        return null;
    }

    private static ModConflicts.Detail detailAt(ModConflicts.Pair p, int instance) {
        for (ModConflicts.Detail d : p.details) if (d.instance == instance) return d;
        return null;
    }

    private static String bad(ModConflicts.Report r, String file) {
        for (ModConflicts.Bad b : r.bad) if (b.file.equals(file)) return b.reason;
        return null;
    }
}
