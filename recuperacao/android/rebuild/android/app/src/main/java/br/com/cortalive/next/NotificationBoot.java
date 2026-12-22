package br.com.cortalive.next;
import android.content.*;
public class NotificationBoot extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i){
        String a=i.getAction();
        if(Intent.ACTION_BOOT_COMPLETED.equals(a)||Intent.ACTION_MY_PACKAGE_REPLACED.equals(a))LiveNotifications.start(c);
    }
}
