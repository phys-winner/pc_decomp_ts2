package org.sims2.port;

/** Separate process and profile; the engine and input UI are shared with Legacy. */
public final class CastawayActivity extends GameActivity {
    @Override String distributionId(){return GamePreferences.CASTAWAY;}
}
