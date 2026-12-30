package rory.bridge;

import android.app.Application;

public class App extends Application {
    @Override public void onCreate() {
        super.onCreate();
        Avisos.canales(this);
        Red.iniciar(this);
    }
}
