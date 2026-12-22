package port.launcher;

import java.util.Random;
import java.util.concurrent.ThreadLocalRandom;

/** A new field for each button instance, including when Android disables animations. */
final class PlayParticles {
    final float[] x = new float[6], phase = new float[6];
    final float start, starX, starY;

    PlayParticles() { this(ThreadLocalRandom.current()); }
    PlayParticles(Random random) {
        start = random.nextFloat(); starX = random.nextFloat(); starY = random.nextFloat();
        for (int i = 0; i < x.length; i++) {
            x[i] = .06f + .88f * (i + random.nextFloat()) / x.length;
            phase[i] = random.nextFloat();
        }
    }
}
