package br.com.cortalive.next;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.os.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.concurrent.*;
import org.json.*;

public class LiveNotifications extends Service {
    static final String SERVICE="cortalive_watch", EVENTS="cortalive_events", STOP="cortalive.stop.notifications";
    static final int WATCH_ID=700;
    private ScheduledExecutorService executor;
    private volatile boolean running;
    private String lastStatus="";
    private SharedPreferences prefs(){return getSharedPreferences("config",MODE_PRIVATE);}
    static boolean permitted(Context c){
        return Build.VERSION.SDK_INT<33 || c.checkSelfPermission("android.permission.POST_NOTIFICATIONS")==PackageManager.PERMISSION_GRANTED;
    }
    static void start(Context c){
        if(!permitted(c)||!c.getSharedPreferences("config",MODE_PRIVATE).getBoolean("notify_enabled",false))return;
        try{c.startForegroundService(new Intent(c,LiveNotifications.class));}catch(RuntimeException e){c.getSharedPreferences("config",MODE_PRIVATE).edit().putString("notify_status","Android bloqueou o serviço: "+e.getClass().getSimpleName()).apply();}
    }
    @Override public IBinder onBind(Intent i){return null;}
    private NotificationManager manager(){return getSystemService(NotificationManager.class);}
    static boolean test(Context c){
        if(!permitted(c))return false;
        NotificationManager nm=c.getSystemService(NotificationManager.class);
        if(!nm.areNotificationsEnabled())return false;
        nm.createNotificationChannel(new NotificationChannel(EVENTS,"Lives e clipes",NotificationManager.IMPORTANCE_DEFAULT));
        if(nm.getNotificationChannel(EVENTS).getImportance()==NotificationManager.IMPORTANCE_NONE)return false;
        nm.notify(702,new Notification.Builder(c,EVENTS).setSmallIcon(R.drawable.ic_notify).setContentTitle("CortaLive · Teste de notificação").setContentText("Se você recebeu este aviso, o Android está permitindo as notificações.").setAutoCancel(true).build());
        return true;
    }
    private PendingIntent openApp(){
        Intent i=new Intent(this,MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(this,0,i,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
    }
    private Notification watch(String status){
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,LiveNotifications.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this,SERVICE).setSmallIcon(R.drawable.ic_notify).setContentTitle("CortaLive · Avisos ativos")
            .setContentText(status).setContentIntent(openApp()).setOnlyAlertOnce(true).setOngoing(true)
            .setShowWhen(false).addAction(new Notification.Action.Builder(null,"Desativar avisos",stop).build()).build();
    }
    @Override public int onStartCommand(Intent i,int flags,int startId){
        if(i!=null&&STOP.equals(i.getAction())){prefs().edit().putBoolean("notify_enabled",false).apply();stopSelf();return START_NOT_STICKY;}
        if(!permitted(this)||!prefs().getBoolean("notify_enabled",false)){stopSelf();return START_NOT_STICKY;}
        NotificationChannel service=new NotificationChannel(SERVICE,"Serviço de avisos",NotificationManager.IMPORTANCE_LOW);
        service.setShowBadge(false);manager().createNotificationChannel(service);
        manager().createNotificationChannel(new NotificationChannel(EVENTS,"Lives e clipes",NotificationManager.IMPORTANCE_DEFAULT));
        Notification n=watch(lastStatus.isEmpty()?"Conectando ao motor...":lastStatus);
        if(Build.VERSION.SDK_INT>=34)startForeground(WATCH_ID,n,ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        else startForeground(WATCH_ID,n);
        if(executor==null){running=true;executor=Executors.newSingleThreadScheduledExecutor();executor.execute(this::tick);}
        return START_STICKY;
    }
    private void status(String s){
        if(running&&!lastStatus.equals(s)){lastStatus=s;prefs().edit().putString("notify_status",s).apply();manager().notify(WATCH_ID,watch(s));}
    }
    private String endpoint(String mode){
        if(mode.equals("vps"))return prefs().getString("vps_address","");
        if(mode.equals("codespaces"))return prefs().getString("codespaces","");
        if(mode.equals("pc"))return prefs().getString("pc_address","");
        return "http://127.0.0.1:8766";
    }
    private static String originKey(String endpoint)throws Exception{
        byte[] b=MessageDigest.getInstance("SHA-256").digest(endpoint.getBytes(StandardCharsets.UTF_8));
        StringBuilder s=new StringBuilder();for(byte v:b)s.append(String.format(java.util.Locale.ROOT,"%02x",v&255));return "notify_cursor_"+s;
    }
    private void tick(){
        long delay=10;
        try{
            if(!running||!permitted(this)||!prefs().getBoolean("notify_enabled",false)){stopSelf();return;}
            String mode=prefs().getString("preferred","termux");
            String endpoint=endpoint(mode).replaceAll("/+$","");
            String key=prefs().getString("key_"+(mode.equals("hybrid")?"termux":mode),"");
            if(endpoint.isEmpty()||key.isEmpty()){status("Abra o app e conecte ao motor");delay=20;}
            else{
                URL base=new URL(endpoint);
                boolean local=base.getProtocol().equals("http")&&(base.getHost().equals("127.0.0.1")||base.getHost().equals("localhost"));
                if(!local&&!base.getProtocol().equals("https")){
                    status("Avisos remotos exigem HTTPS");delay=30;
                }else{
                    if(base.getUserInfo()!=null||!base.getPath().isEmpty()||base.getQuery()!=null||base.getRef()!=null)throw new IOException("invalid origin");
                    String cursorKey=originKey(endpoint);long cursor=prefs().getLong(cursorKey,0);
                    long since=prefs().getLong("notify_since",System.currentTimeMillis()/1000);
                    HttpURLConnection conn=(HttpURLConnection)new URL(endpoint+"/api/phone-events?after="+cursor+"&since="+since).openConnection();
                    conn.setConnectTimeout(4000);conn.setReadTimeout(5000);conn.setInstanceFollowRedirects(false);
                    conn.setRequestProperty("Authorization","Bearer "+key);
                    try{
                        if(conn.getResponseCode()!=200)throw new IOException("engine unavailable");
                        ByteArrayOutputStream out=new ByteArrayOutputStream();
                        try(InputStream input=conn.getInputStream()){byte[] b=new byte[4096];int count;while((count=input.read(b))!=-1){if(out.size()+count>150000)throw new IOException("response too large");out.write(b,0,count);}}
                        JSONObject result=new JSONObject(out.toString("UTF-8"));JSONArray list=result.getJSONArray("events");
                        // Do not dispatch stale responses after the motor or settings change.
                        if(!running||!prefs().getBoolean("notify_enabled",false)||!endpoint.equals(endpoint(prefs().getString("preferred","termux")).replaceAll("/+$","")))return;
                        if(!manager().areNotificationsEnabled() || manager().getNotificationChannel(EVENTS).getImportance()==NotificationManager.IMPORTANCE_NONE){
                            status("Canal de avisos bloqueado pelo Android");return;
                        }
                        for(int x=0;x<list.length();x++){
                            JSONObject e=list.getJSONObject(x);long seq=e.getLong("seq");if(seq<=cursor)continue;
                            String kind=e.optString("kind"),name=e.optString("name","Canal"),platform=e.optString("platform","");
                            if("live_started".equals(kind)||("clip_ready".equals(kind)&&prefs().getBoolean("notify_clips",false))){
                                boolean live="live_started".equals(kind);
                                Notification n=new Notification.Builder(this,EVENTS).setSmallIcon(R.drawable.ic_notify)
                                  .setContentTitle(live?"Monitoramento iniciado":"Clipe pronto")
                                  .setContentText(name+(platform.isEmpty()?"":" · "+platform.toUpperCase(java.util.Locale.ROOT)))
                                  .setStyle(new Notification.BigTextStyle().bigText(name+(live?" — captura confirmada. Os cortes serão analisados automaticamente.":" — novo corte disponível no CortaLive.")))
                                  .setAutoCancel(true).setContentIntent(openApp()).setWhen((long)(e.optDouble("created",System.currentTimeMillis()/1000.0)*1000)).build();
                                manager().notify(cursorKey+":"+seq,701,n);prefs().edit().putLong("notify_last_event",System.currentTimeMillis()).apply();
                            }
                            cursor=seq;prefs().edit().putLong(cursorKey,cursor).commit();
                        }
                        prefs().edit().putLong("notify_last_poll",System.currentTimeMillis()).apply();
                        status("Motor conectado · aguardando eventos");
                        if(list.length()==100)delay=1;
                    }finally{conn.disconnect();}
                }
            }
        }catch(Exception e){status("Motor indisponível · tentando reconectar");delay=30;}
        finally{if(running&&executor!=null&&!executor.isShutdown())try{executor.schedule(this::tick,delay,TimeUnit.SECONDS);}catch(RejectedExecutionException ignored){}}
    }
    @Override public void onDestroy(){running=false;prefs().edit().putString("notify_status","Serviço de avisos parado").apply();if(executor!=null)executor.shutdownNow();stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();}
}
