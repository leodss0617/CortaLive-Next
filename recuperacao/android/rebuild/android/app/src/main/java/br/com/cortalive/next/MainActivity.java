package br.com.cortalive.next;

import android.app.Activity;
import android.app.PendingIntent;
import android.app.RecoverableSecurityException;
import android.content.IntentSender;
import android.os.Bundle;
import android.os.Build;
import android.content.Intent;
import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;
import android.graphics.Color;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebView;
import android.webkit.WebMessage;
import android.webkit.WebMessagePort;
import android.webkit.WebViewClient;
import android.webkit.WebChromeClient;
import android.content.pm.ActivityInfo;
import android.widget.FrameLayout;
import android.webkit.WebSettings;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.graphics.drawable.GradientDrawable;
import android.widget.TextView;
import android.widget.Toast;
import android.provider.MediaStore;
import android.os.Environment;
import android.content.ContentValues;
import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.io.ByteArrayOutputStream;
import android.app.AlertDialog;
import org.json.JSONArray;
import java.util.ArrayList;
import java.util.List;

public class MainActivity extends Activity {
 private String server="";private String backendName="";private boolean switching=false;private static final String TERMUX="http://127.0.0.1:8766";private WebView web;private LinearLayout root; private View customView; private WebChromeClient.CustomViewCallback fullScreenCallback; private int orientationBefore=ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;
 private static final int STUDIO_FILES=2702;
 private android.webkit.ValueCallback<Uri[]> studioFiles;
 private boolean studioFilesMultiple,studioGallery,studioPhotoPicker;
 private void finishStudioFiles(Uri[] files){
   android.webkit.ValueCallback<Uri[]> callback=studioFiles;
   studioFiles=null;studioFilesMultiple=false;studioGallery=false;studioPhotoPicker=false;
   if(callback!=null)callback.onReceiveValue(files);
 }
 private boolean allowedStudioFile(Uri uri){
   if(uri==null||!"content".equals(uri.getScheme())||uri.getAuthority()==null
     ||uri.getAuthority().contains("@")||uri.getAuthority().startsWith(getPackageName()+"."))return false;
   try{
     if(studioPhotoPicker
          ? !StudioPicker.photoUri(uri.getAuthority(),uri.getPath())
          : !android.provider.DocumentsContract.isDocumentUri(this,uri))return false;
     if(checkUriPermission(uri,android.os.Process.myPid(),android.os.Process.myUid(),Intent.FLAG_GRANT_READ_URI_PERMISSION)
          !=android.content.pm.PackageManager.PERMISSION_GRANTED)return false;
     return StudioPicker.mediaType(getContentResolver().getType(uri),studioGallery);
   }catch(RuntimeException ex){return false;}
 }
 private FrameLayout dashboardFrame;
 private InlinePokeIdle inlineGame;
 private InlineKickChat inlineKickChat;
 private WebMessagePort kickPort;
 private boolean liveViewportWide=false;
 private int normalUiFlags,normalBarsBehavior;
 private void applyLiveBars(boolean hide){
   View decor=getWindow().getDecorView();
   if(Build.VERSION.SDK_INT>=30){
     android.view.WindowInsetsController controller=getWindow().getInsetsController();
     if(controller!=null){
       if(hide){
         controller.setSystemBarsBehavior(android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
         controller.hide(android.view.WindowInsets.Type.systemBars());
       }else{
         controller.show(android.view.WindowInsets.Type.systemBars());
         controller.setSystemBarsBehavior(normalBarsBehavior);
       }
     }
   }else{
     if(hide)decor.setSystemUiVisibility(normalUiFlags|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY|
       View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION);
     else decor.setSystemUiVisibility(normalUiFlags);
   }
   if(root!=null)root.requestApplyInsets();
 }
 private void setLiveViewport(boolean wide){
   if(liveViewportWide!=wide){
     if(wide){
       normalUiFlags=getWindow().getDecorView().getSystemUiVisibility();
       if(Build.VERSION.SDK_INT>=30){
         android.view.WindowInsetsController controller=getWindow().getInsetsController();
         normalBarsBehavior=controller==null?android.view.WindowInsetsController.BEHAVIOR_DEFAULT:controller.getSystemBarsBehavior();
       }
     }
     liveViewportWide=wide;
   }else if(!wide)return;
   if(wide&&inlineKickChat!=null)inlineKickChat.hide();
   applyLiveBars(wide);
 }
 private void clearLiveViewport(){
   if(!liveViewportWide)return;
   setLiveViewport(false);
   setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
 }
 @Override public void onWindowFocusChanged(boolean focused){
   super.onWindowFocusChanged(focused);
   if(focused){if(liveViewportWide)applyLiveBars(true);}
 }

 private void closeKickPane(){
   if(kickPort!=null){kickPort.close();kickPort=null;}
   if(inlineKickChat!=null){inlineKickChat.destroy();inlineKickChat=null;}
 }
 private void connectKickPane(WebView view,String url){
   if(view!=web||!localKickScreen()||!"http://127.0.0.1:8766/".equals(url))return;
   closeKickPane();
   WebMessagePort[] ports=view.createWebMessageChannel();
   kickPort=ports[0];
   kickPort.setWebMessageCallback(new WebMessagePort.WebMessageCallback(){
    @Override public void onMessage(WebMessagePort port,WebMessage msg){
     if(port!=kickPort||!trustedInlineDashboard()||!localKickScreen()||!hasWindowFocus())return;
     String data=msg.getData();
     if(data==null||data.length()>256)return;
     if("live-wide:on".equals(data)||"live-wide:off".equals(data)){
       setLiveViewport("live-wide:on".equals(data));return;
     }
     if(liveViewportWide){if(inlineKickChat!=null)inlineKickChat.hide();return;}
     if(data.isEmpty()){if(inlineKickChat!=null)inlineKickChat.hide();return;}
     try{
      JSONArray a=new JSONArray(data);if(a.length()!=7||!InlineKickChat.channel(a.getString(0)))return;
      int[] box=GamePaneBounds.rect(a.getDouble(1),a.getDouble(2),a.getDouble(3),a.getDouble(4),a.getDouble(5),a.getDouble(6),dashboardFrame.getWidth(),dashboardFrame.getHeight());
      if(box==null){if(inlineKickChat!=null)inlineKickChat.hide();return;}
      if(inlineKickChat==null)inlineKickChat=new InlineKickChat(MainActivity.this,dashboardFrame);
      inlineKickChat.show(a.getString(0),box);
     }catch(Exception e){if(inlineKickChat!=null)inlineKickChat.hide();}
    }
   });
   view.postWebMessage(new WebMessage("cortalive-kick-chat-v1",new WebMessagePort[]{ports[1]}),Uri.parse("http://127.0.0.1:8766"));
 }
 private android.window.OnBackInvokedCallback platformBack;
 private final int bg=Color.rgb(9,17,30),accent=Color.rgb(16,214,161);
 private SharedPreferences prefs(){return getSharedPreferences("config",MODE_PRIVATE);}
 private TextView txt(String value,int size){TextView t=new TextView(this);t.setText(value);t.setTextSize(size);t.setTextColor(Color.WHITE);t.setPadding(18,18,18,18);return t;}
 @Override public void onCreate(Bundle b){super.onCreate(b);getWindow().setStatusBarColor(bg);getWindow().setNavigationBarColor(bg);if(!prefs().getBoolean("setup26",false))prefs().edit().putString("preferred","termux").putBoolean("setup26",true).apply();
    if(Build.VERSION.SDK_INT>=33){
      platformBack=this::onBackPressed;
      getOnBackInvokedDispatcher().registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,platformBack);
    }
    server=TERMUX;routeBackend();
    if(!prefs().contains("notify_enabled"))prefs().edit().putBoolean("notify_enabled",true).putLong("notify_since",System.currentTimeMillis()/1000).apply();
    ensureNotifications(true);}
 private void ensureNotifications(boolean ask){
    if(!prefs().getBoolean("notify_enabled",false)){stopService(new Intent(this,LiveNotifications.class));return;}
    if(Build.VERSION.SDK_INT>=33&&checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=android.content.pm.PackageManager.PERMISSION_GRANTED){
      if(ask&&!prefs().getBoolean("notify_permission_asked",false)){prefs().edit().putBoolean("notify_permission_asked",true).apply();requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},481);}
      return;
    }
    LiveNotifications.start(this);
 }
 @Override public void onRequestPermissionsResult(int request,String[] permissions,int[] results){
    super.onRequestPermissionsResult(request,permissions,results);if(request==481)ensureNotifications(false);
 }
 @Override protected void onResume(){super.onResume();if(inlineGame!=null)inlineGame.resume();ensureNotifications(false);if(localKickScreen())web.evaluateJavascript("if(window.CortaLiveKickRefresh)window.CortaLiveKickRefresh()",null);}
 @Override protected void onPause(){if(inlineGame!=null)inlineGame.pause();if(inlineKickChat!=null)inlineKickChat.hide();super.onPause();}
 private void notificationSettings(){
    LinearLayout holder=new LinearLayout(this);holder.setOrientation(1);holder.setPadding(dp(18),dp(12),dp(18),dp(12));
    CheckBox enabled=new CheckBox(this);enabled.setText("Ativar avisos de início de monitoramento");enabled.setChecked(prefs().getBoolean("notify_enabled",true));holder.addView(enabled);
    CheckBox clips=new CheckBox(this);clips.setText("Avisar quando um clipe estiver pronto");clips.setChecked(prefs().getBoolean("notify_clips",false));holder.addView(clips);
    holder.addView(line("Os avisos são do CortaLive. Funcionam em segundo plano enquanto o serviço estiver ativo; o Android pode restringi-lo. Não repetem a cada reconexão.",13,0xffb3c4d5));
    long last=prefs().getLong("notify_last_poll",0);
    holder.addView(line("Estado: "+prefs().getString("notify_status","Ainda não verificado")+(last>0?"\nÚltima consulta: "+new java.text.SimpleDateFormat("dd/MM HH:mm:ss",java.util.Locale.getDefault()).format(new java.util.Date(last)):""),13,0xffb3c4d5));
    Button test=styledButton("Enviar notificação de teste",true);holder.addView(test);
    test.setOnClickListener(v->{
        if(!LiveNotifications.test(this)){
            Toast.makeText(this,"Permita as notificações nas configurações do Android.",Toast.LENGTH_LONG).show();
            startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName()));
        }else Toast.makeText(this,"Teste enviado ao Android. Confira a barra de notificações.",Toast.LENGTH_LONG).show();
    });
    Button system=styledButton("Permissões do Android",false);holder.addView(system);
    system.setOnClickListener(v->startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName())));
    new AlertDialog.Builder(this).setTitle("Notificações do CortaLive").setView(holder).setNegativeButton("Cancelar",null).setPositiveButton("Salvar",(d,w)->{
       SharedPreferences.Editor edit=prefs().edit().putBoolean("notify_enabled",enabled.isChecked()).putBoolean("notify_clips",clips.isChecked());
       if(enabled.isChecked()&&!prefs().getBoolean("notify_enabled",false))edit.putLong("notify_since",System.currentTimeMillis()/1000);
       if(enabled.isChecked())edit.putBoolean("notify_permission_asked",false);
       edit.apply();ensureNotifications(true);
    }).show();
 }
 private void setup(){
    disposeInline();
    root=new LinearLayout(this);
    root.setOrientation(1);
    root.setBackgroundColor(bg);
    setContentView(root);
    // Android 15 targetSdk 35 draws behind system bars; apply real safe insets.
    if(Build.VERSION.SDK_INT>=30){
      getWindow().setDecorFitsSystemWindows(false);
      root.setOnApplyWindowInsetsListener((v,insets)->{
        android.graphics.Insets bars=insets.getInsets(
          android.view.WindowInsets.Type.displayCutout() |
          (liveViewportWide?0:android.view.WindowInsets.Type.systemBars()));
        v.setPadding(bars.left,bars.top,bars.right,bars.bottom);
        return insets;
      });
      root.requestApplyInsets();
    } else {
      root.setFitsSystemWindows(true);
    }
  }

 private boolean health(String address){
  HttpURLConnection conn=null;
  try{
   if(address==null||address.trim().isEmpty())return false;
   URL url=new URL(address.replaceAll("/+$","")+"/health");
   if(!"https".equalsIgnoreCase(url.getProtocol()) && !("http".equalsIgnoreCase(url.getProtocol()) &&
      (InetAddress.getByName(url.getHost()).isSiteLocalAddress() || "127.0.0.1".equals(url.getHost()) || "localhost".equalsIgnoreCase(url.getHost()))))return false;
   conn=(HttpURLConnection)url.openConnection();
   conn.setConnectTimeout(2000);conn.setReadTimeout(2500);conn.setUseCaches(false);
   if(conn.getResponseCode()!=200)return false;
   try(InputStream input=conn.getInputStream()){
      byte[] b=new byte[250];int n=input.read(b);
      return n>0 && new String(b,0,n,StandardCharsets.UTF_8).contains("\"ok\": true");
   }
  }catch(Exception ignored){return false;}
  finally{if(conn!=null)conn.disconnect();}
 }
 private synchronized boolean lockRoute(){if(switching)return false;switching=true;return true;}
 private String preferred(){return prefs().getString("preferred","termux");}
 private String modeName(String choice){
   if("codespaces".equals(choice))return "Codespaces";
   if("pc".equals(choice))return "PC auxiliar";
   if("vps".equals(choice))return "VPS Ubuntu";
   if("hybrid".equals(choice))return "Híbrido Termux + VPS";
   return "Termux";
 }
 private String endpoint(String choice){
   if("codespaces".equals(choice))return prefs().getString("codespaces","");
   if("pc".equals(choice))return prefs().getString("pc_address","");
   if("vps".equals(choice))return prefs().getString("vps_address","");
   if("hybrid".equals(choice))return TERMUX;
   return TERMUX;
 }
 private String pairingProfile(){return "hybrid".equals(preferred())?"termux":preferred();}
 private void routeBackend(){
   if(!lockRoute())return;
   final String mode=preferred(), target=endpoint(mode);
   final String name=modeName(mode);
   new Thread(()->{
     boolean live=health(target);
     runOnUiThread(()->{
       switching=false;
       server=target;backendName=name;
       if(live){dashboard();}
       else{
         config();
         Toast.makeText(this,name+" indisponível. Verifique o endereço e o motor.",Toast.LENGTH_LONG).show();
       }
     });
   },"cortalive-backend-route").start();
 }
 private GradientDrawable surface(int color,int border,int radius){
   GradientDrawable d=new GradientDrawable();
   d.setColor(color);d.setCornerRadius(dp(radius));d.setStroke(dp(1),border);return d;
 }
 private TextView line(String value,int size,int color){
   TextView t=new TextView(this);t.setText(value);t.setTextColor(color);t.setTextSize(size);
   t.setPadding(0,dp(5),0,dp(5));return t;
 }
 private EditText addressInput(String value,String hint){
   EditText field=new EditText(this);
   field.setSingleLine(true);field.setHorizontallyScrolling(true);
   field.setText(value);field.setHint(hint);field.setTextSize(15);
   field.setTextColor(Color.WHITE);field.setHintTextColor(0xff8193ad);
   field.setPadding(dp(12),dp(12),dp(12),dp(12));
   field.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_URI);
   field.setBackground(surface(0xff081423,0xff36465c,14));
   return field;
 }
 private Button styledButton(String label,boolean primary){
   Button b=new Button(this);
   b.setText(label);b.setTextSize(14);b.setAllCaps(false);
   b.setTextColor(primary?0xff031421:Color.WHITE);
   b.setBackground(surface(primary?accent:0xff1e3048,primary?accent:0xff35475c,16));b.setMinHeight(dp(46));
   return b;
 }
 private int dp(int n){return (int)(n*getResources().getDisplayMetrics().density+0.5f);}
 private void openWebCodespaces(){
   // Keep the GitHub workspace inside CortaLive. External browser is an explicit fallback.
   startActivity(new Intent(this,CodespacesActivity.class));
 }
 private void editMotorAddress(String which){
   final boolean cloud="codespaces".equals(which),vps="vps".equals(which);
   final String key=cloud?"codespaces":(vps?"vps_address":"pc_address");
   final EditText field=addressInput(prefs().getString(key,""),
        cloud?"https://meu-motor-8766.app.github.dev":(vps?"https://cortalive.example.com":"http://192.168.1.5:8766"));
   LinearLayout holder=new LinearLayout(this);
   holder.setOrientation(1);holder.setPadding(dp(16),dp(8),dp(16),dp(8));
   holder.addView(field,new LinearLayout.LayoutParams(-1,dp(56)));
   new AlertDialog.Builder(this).setTitle(cloud?"Endereço do Codespaces":(vps?"Endereço do VPS":"Endereço do PC"))
      .setView(holder).setNegativeButton("Cancelar",null)
      .setPositiveButton("Salvar",(d,w)->{
          String value=field.getText().toString().trim().replaceAll("/+$","");
          if(cloud&&!value.isEmpty()&&!(value.startsWith("https://")&&value.endsWith(".app.github.dev"))){
             Toast.makeText(this,"Use endereço HTTPS do Codespaces",Toast.LENGTH_LONG).show();return;
          }
          if(vps&&!value.isEmpty()&&!value.matches("https://[^/@]+(:[0-9]+)?")){
             Toast.makeText(this,"O VPS exige um endereço HTTPS sem caminho",Toast.LENGTH_LONG).show();return;
          }
          if(!cloud&&!vps&&!value.isEmpty()&&!value.matches("https?://[^/]+(:[0-9]+)?")){
             Toast.makeText(this,"Digite um endereço de PC válido",Toast.LENGTH_LONG).show();return;
          }
          prefs().edit().putString(key,value).apply();
          config();
      }).show();
 }
 private void motorCard(LinearLayout target,String title,String subtitle,String kind){
   boolean selected=preferred().equals(kind);
   LinearLayout card=new LinearLayout(this);card.setOrientation(1);
   card.setPadding(dp(16),dp(11),dp(16),dp(11));
   card.setBackground(surface(selected?0xff143b3b:0xff142339,
        selected?accent:0xff31445a,14));
   TextView label=line((selected?"✓  ":"")+title,16,selected?accent:Color.WHITE);
   label.setTypeface(null,android.graphics.Typeface.BOLD);card.addView(label);
   TextView desc=line(subtitle,12,0xffb3c4d5);desc.setMaxLines(2);card.addView(desc);
   LinearLayout.LayoutParams size=new LinearLayout.LayoutParams(-1,-2);
   size.bottomMargin=dp(10);target.addView(card,size);
   card.setOnClickListener(v->{
      String address=endpoint(kind);
      if(address==null||address.isEmpty()){
          editMotorAddress(kind);return;
      }
      if("hybrid".equals(kind)){
          StringBuilder active=new StringBuilder();
          for(String remote:new String[]{"vps","codespaces","pc"}){
              try{JSONArray urls=new JSONArray(prefs().getString("active_urls_"+remote,"[]"));if(urls.length()>0){
                  if(active.length()>0)active.append(", ");active.append(modeName(remote)).append(" (").append(urls.length()).append(")");
              }}catch(Exception ignored){}
          }
          if(active.length()>0){
              new AlertDialog.Builder(this).setTitle("Capturas em outro motor")
                .setMessage("Há lives lembradas em "+active+". O modo híbrido não transfere nem inicia essas capturas. Encerre-as no motor atual antes de criar a mesma captura no Termux.")
                .setNegativeButton("Cancelar",null)
                .setPositiveButton("Abrir híbrido",(d,w)->{prefs().edit().putString("preferred",kind).apply();routeBackend();}).show();
              return;
          }
      }
      prefs().edit().putString("preferred",kind).apply();
      routeBackend();
   });
 }
 private void config(){
   setup();
   ScrollView scroll=new ScrollView(this);scroll.setFillViewport(false);
   root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
   LinearLayout panel=new LinearLayout(this);panel.setOrientation(1);
   panel.setPadding(dp(18),dp(14),dp(18),dp(22));scroll.addView(panel);
   TextView heading=line("Motores e conexão",21,Color.WHITE);
   heading.setTypeface(null,android.graphics.Typeface.BOLD);panel.addView(heading);
   panel.addView(line("Escolha onde processar seus cortes.",13,0xffa6bad0));
   TextView active=line("EM USO  ·  "+modeName(preferred()),12,accent);
   active.setTypeface(null,android.graphics.Typeface.BOLD);panel.addView(active);
   Button back=styledButton("← Voltar ao painel",false);
   LinearLayout.LayoutParams backBox=new LinearLayout.LayoutParams(-1,dp(48));
   backBox.bottomMargin=dp(14);panel.addView(back,backBox);
   back.setOnClickListener(v->routeBackend());
   motorCard(panel,"Termux local","Principal · funciona neste celular","termux");
   motorCard(panel,"GitHub Codespaces","Nuvem · uso sob demanda","codespaces");
   motorCard(panel,"PC auxiliar","Computador autorizado · rede privada","pc");
   motorCard(panel,"VPS Ubuntu","Servidor independente · HTTPS e chave próprios","vps");
   TextView quick=line("ACESSO RÁPIDO",12,accent);
   quick.setTypeface(null,android.graphics.Typeface.BOLD);panel.addView(quick);
   Button open=styledButton("☁ Codespaces dentro do CortaLive",true);
   LinearLayout.LayoutParams action=new LinearLayout.LayoutParams(-1,dp(50));
   action.bottomMargin=dp(9);panel.addView(open,action);
   open.setOnClickListener(v->openWebCodespaces());
   Button editCloud=styledButton("Editar endereço do Codespaces",false);
   LinearLayout.LayoutParams small=new LinearLayout.LayoutParams(-1,dp(48));
   small.bottomMargin=dp(8);panel.addView(editCloud,small);
   editCloud.setOnClickListener(v->editMotorAddress("codespaces"));
   Button editPc=styledButton("Editar endereço do PC",false);
   LinearLayout.LayoutParams small2=new LinearLayout.LayoutParams(-1,dp(48));
   small2.bottomMargin=dp(8);panel.addView(editPc,small2);
   editPc.setOnClickListener(v->editMotorAddress("pc"));
   Button editVps=styledButton("Editar endereço do VPS",false);
   LinearLayout.LayoutParams vpsBox=new LinearLayout.LayoutParams(-1,dp(48));
   vpsBox.bottomMargin=dp(8);panel.addView(editVps,vpsBox);
   editVps.setOnClickListener(v->editMotorAddress("vps"));
   Button test=styledButton("Testar conexão selecionada",false);
   LinearLayout.LayoutParams small3=new LinearLayout.LayoutParams(-1,dp(48));
   small3.bottomMargin=dp(8);panel.addView(test,small3);
   test.setOnClickListener(v->{
      test.setEnabled(false);test.setText("Verificando...");
      new Thread(()->{
        boolean ok=health(endpoint(preferred()));
        runOnUiThread(()->{test.setEnabled(true);test.setText(
          ok?"✓ Motor responde normalmente":"Motor indisponível — conferir endereço");});
      },"cortalive-test-connection").start();
   });
   Button hybrid=styledButton("Configurar análise híbrida",false);
  LinearLayout.LayoutParams hybridLp=new LinearLayout.LayoutParams(-1,dp(48));
  hybridLp.bottomMargin=dp(8);panel.addView(hybrid,hybridLp);
  hybrid.setOnClickListener(v->hybridSetup());
  Button notices=styledButton("Notificações do CortaLive",false);panel.addView(notices,new LinearLayout.LayoutParams(-1,dp(48)));notices.setOnClickListener(v->notificationSettings());
  panel.addView(line("Cada motor tem chave e endereço próprios. O app preserva o pareamento de cada um.",12,0xff8397ac));
 }
 private void hybridSetup(){
   LinearLayout box=new LinearLayout(this);box.setOrientation(1);box.setPadding(dp(18),dp(10),dp(18),dp(4));
   EditText address=addressInput(prefs().getString("vps_address",""),"https://cortalive.example.com");
   EditText token=new EditText(this);token.setSingleLine(true);token.setTextSize(15);
   token.setTextColor(Color.WHITE);token.setHintTextColor(0xff8193ad);
   token.setInputType(android.text.InputType.TYPE_CLASS_TEXT|android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
   token.setText(prefs().getString("key_vps",""));token.setHint("Chave de pareamento da VPS");
   token.setPadding(dp(12),dp(12),dp(12),dp(12));token.setBackground(surface(0xff081423,0xff36465c,14));
   CheckBox enabled=new CheckBox(this);enabled.setText("Ativar análise Gemini na VPS");
   enabled.setTextColor(Color.WHITE);enabled.setChecked(prefs().getBoolean("hybrid_enabled",false));
   CheckBox consent=new CheckBox(this);consent.setText("Autorizo enviar os clipes selecionados e seus metadados para análise Gemini na VPS.");
   consent.setTextColor(Color.WHITE);consent.setChecked(prefs().getBoolean("hybrid_media_consent",false));
   box.addView(line("Termux segue responsável pela captura e renderização. A chave Gemini permanece somente na VPS.",13,0xffa6b5c7));
   box.addView(address,new LinearLayout.LayoutParams(-1,dp(54)));
   box.addView(token,new LinearLayout.LayoutParams(-1,dp(54)));
   box.addView(enabled);box.addView(consent);
   new AlertDialog.Builder(this).setTitle("Modo híbrido").setView(box)
     .setNegativeButton("Cancelar",null)
     .setNeutralButton("Desativar",(d,w)->configureHybridServer(false,false,prefs().getString("vps_address",""),prefs().getString("key_vps","")))
     .setPositiveButton("Salvar",(d,w)->{
       String endpoint=address.getText().toString().trim().replaceAll("/+$","");
       String pairing=token.getText().toString().trim();
       if(!endpoint.matches("https://[^/@]+(:[0-9]+)?")){
         Toast.makeText(this,"Informe o endereço HTTPS da VPS.",Toast.LENGTH_LONG).show();return;
       }
       if(enabled.isChecked()&&!consent.isChecked()){
         Toast.makeText(this,"Confirme o consentimento de envio de mídia.",Toast.LENGTH_LONG).show();return;
       }
       if(enabled.isChecked()&&pairing.length()<16){
         Toast.makeText(this,"Informe a chave de pareamento exclusiva da VPS.",Toast.LENGTH_LONG).show();return;
       }
       prefs().edit().putString("vps_address",endpoint).putString("key_vps",pairing)
         .putBoolean("hybrid_enabled",enabled.isChecked()).putBoolean("hybrid_media_consent",consent.isChecked()).apply();
       configureHybridServer(enabled.isChecked(),consent.isChecked(),endpoint,pairing);
     }).show();
 }
 private void configureHybridServer(boolean enabled,boolean consent,String endpoint,String token){
   new Thread(()->{
     HttpURLConnection con=null;
     try{
       String cookie=CookieManager.getInstance().getCookie(TERMUX);
       if(cookie==null||!cookie.contains("cortalive_session"))throw new Exception("Conecte-se ao Termux antes de configurar o modo híbrido.");
       JSONObject body=new JSONObject();body.put("enabled",enabled);body.put("media_consent",consent);
       body.put("endpoint",endpoint);body.put("token",token);
       con=(HttpURLConnection)new URL(TERMUX+"/api/hybrid/config").openConnection();
       con.setRequestMethod("POST");con.setConnectTimeout(8000);con.setReadTimeout(12000);
       con.setRequestProperty("Cookie",cookie);con.setRequestProperty("Content-Type","application/json");
       con.setDoOutput(true);byte[] bytes=body.toString().getBytes(StandardCharsets.UTF_8);
       try(OutputStream out=con.getOutputStream()){out.write(bytes);}
       int code=con.getResponseCode();
       runOnUiThread(()->Toast.makeText(this,code==200?(enabled?"Modo híbrido configurado.":"Análise híbrida desativada."):"Não foi possível salvar o modo híbrido.",Toast.LENGTH_LONG).show());
     }catch(Exception e){runOnUiThread(()->Toast.makeText(this,"Conecte-se ao Termux e confira o pareamento da VPS.",Toast.LENGTH_LONG).show());}
     finally{if(con!=null)con.disconnect();}
   },"cortalive-hybrid-config").start();
 }
 private void dashboard(){setup();
 dashboardFrame=new FrameLayout(this);
 root.addView(dashboardFrame,new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,0,1));
 web=new WebView(this);web.setBackgroundColor(bg);web.getSettings().setJavaScriptEnabled(true);web.getSettings().setDomStorageEnabled(true);web.getSettings().setAllowFileAccess(false);web.getSettings().setAllowContentAccess(false);web.getSettings().setMediaPlaybackRequiresUserGesture(false);
 web.getSettings().setMixedContentMode(android.webkit.WebSettings.MIXED_CONTENT_NEVER_ALLOW);
 CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(web,true);web.addJavascriptInterface(new Bridge(),"CortaLiveAndroid");
 web.setWebChromeClient(new WebChromeClient(){
  @Override public boolean onShowFileChooser(WebView view,android.webkit.ValueCallback<Uri[]> callback,FileChooserParams params){
   if(view!=web||!trustedInlineDashboard()||studioFiles!=null||params==null
       ||(params.getMode()!=FileChooserParams.MODE_OPEN&&params.getMode()!=FileChooserParams.MODE_OPEN_MULTIPLE))return false;
   studioFiles=callback;
   studioFilesMultiple=params.getMode()==FileChooserParams.MODE_OPEN_MULTIPLE;
   studioGallery=StudioPicker.gallery(params.getAcceptTypes());
   if(studioGallery){
     Intent photos=new Intent(android.provider.MediaStore.ACTION_PICK_IMAGES);
     photos.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
     if(studioFilesMultiple){
       int max=Build.VERSION.SDK_INT>=33?Math.min(StudioPicker.MAX_GALLERY,android.provider.MediaStore.getPickImagesMaxLimit()):StudioPicker.MAX_GALLERY;
       if(max>1)photos.putExtra(android.provider.MediaStore.EXTRA_PICK_IMAGES_MAX,max);
     }
     studioPhotoPicker=true;
     try{startActivityForResult(photos,STUDIO_FILES);return true;}
     catch(android.content.ActivityNotFoundException missing){
       studioPhotoPicker=false;
       Toast.makeText(MainActivity.this,"Galeria do Android indisponível. Abrindo fotos e vídeos em Arquivos.",Toast.LENGTH_LONG).show();
     }catch(RuntimeException error){
       finishStudioFiles(null);
       Toast.makeText(MainActivity.this,"Não foi possível abrir a galeria do Android",Toast.LENGTH_LONG).show();
       return true;
     }
   }
   Intent pick=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
   pick.putExtra(Intent.EXTRA_MIME_TYPES,studioGallery
     ? new String[]{"video/*","image/*"}
     : new String[]{"video/*","audio/*","image/jpeg","image/png","image/webp","application/ogg"});
   pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,studioFilesMultiple);
   pick.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
   try{startActivityForResult(pick,STUDIO_FILES);}
   catch(RuntimeException ex){
     finishStudioFiles(null);
     Toast.makeText(MainActivity.this,"Não foi possível abrir Arquivos do Android",Toast.LENGTH_LONG).show();
   }
   return true;
  }
  @Override public void onShowCustomView(View view,CustomViewCallback callback){
   if(customView!=null){callback.onCustomViewHidden();return;}
   customView=view;fullScreenCallback=callback;orientationBefore=getRequestedOrientation();
   FrameLayout decor=(FrameLayout)getWindow().getDecorView();
   decor.addView(view,new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.MATCH_PARENT));
   web.setVisibility(View.GONE);
   setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
  }
  @Override public void onHideCustomView(){
   if(customView==null)return;
   FrameLayout decor=(FrameLayout)getWindow().getDecorView();
   decor.removeView(customView);customView=null;
   web.setVisibility(View.VISIBLE);setRequestedOrientation(orientationBefore);
   if(fullScreenCallback!=null)fullScreenCallback.onCustomViewHidden();
   fullScreenCallback=null;
  }
 });web.setWebViewClient(new WebViewClient(){
 @Override public void onPageStarted(WebView view,String url,android.graphics.Bitmap icon){
   super.onPageStarted(view,url,icon);clearLiveViewport();hideInline();closeKickPane();
 }
 @Override public void onPageFinished(WebView view,String url){super.onPageFinished(view,url);injectSavedPairing(view,url);connectKickPane(view,url);view.evaluateJavascript("(function(){if(document.getElementById('openEngineMenu'))return;var h=document.querySelector('.topbar');if(!h)return;var b=document.createElement('button');b.textContent='⚡';b.title='Motores CortaLive';b.className='settings-gear';b.onclick=function(){CortaLiveAndroid.openEngineMenu()};h.appendChild(b)})();",null);} @Override public boolean shouldOverrideUrlLoading(WebView view,android.webkit.WebResourceRequest req){if(!req.isForMainFrame())return false;Uri uri=req.getUrl();Uri base=Uri.parse(server);if(uri.getHost()!=null && uri.getHost().equalsIgnoreCase(base.getHost()) && uri.getPort()==base.getPort())return false;String host=uri.getHost()==null?"":uri.getHost().toLowerCase(java.util.Locale.ROOT);if(host.equals("github.com")||host.equals("github.dev")||host.endsWith(".github.dev")){Intent inside=new Intent(MainActivity.this,CodespacesActivity.class);inside.putExtra("url",uri.toString());startActivity(inside);return true;}startActivity(new Intent(Intent.ACTION_VIEW,uri));return true;}});
 dashboardFrame.addView(web,new FrameLayout.LayoutParams(-1,-1));web.loadUrl(server+"/"); }
 private boolean trustedInlineDashboard(){
   if(web==null||dashboardFrame==null||web.getUrl()==null||customView!=null)return false;
   Uri page=Uri.parse(web.getUrl()),base=Uri.parse(server);
   return base.getScheme()!=null&&base.getScheme().equalsIgnoreCase(page.getScheme())
     &&base.getHost()!=null&&base.getHost().equalsIgnoreCase(page.getHost())
     &&base.getPort()==page.getPort()&&page.getUserInfo()==null
     &&("/".equals(page.getPath())||"".equals(page.getPath()));
 }
 private void hideInline(){
   if(inlineGame!=null)inlineGame.hide();
 }
 private void disposeInline(){
   clearLiveViewport();hideInline();closeKickPane();
   if(inlineGame!=null){inlineGame.destroy();inlineGame=null;}
   dashboardFrame=null;
 }
 private void syncInline(String geometry){
   if(!trustedInlineDashboard()){hideInline();return;}
   if("park".equals(geometry)){
     if(inlineGame==null)inlineGame=new InlinePokeIdle(MainActivity.this,dashboardFrame);
     inlineGame.preload();
     inlineGame.park();
     return;
   }
   if(geometry.isEmpty()){hideInline();return;}
   try{
     JSONArray a=new JSONArray(geometry);
     if(a.length()!=6){hideInline();return;}
     int[] area=GamePaneBounds.rect(a.getDouble(0),a.getDouble(1),a.getDouble(2),a.getDouble(3),a.getDouble(4),a.getDouble(5),
                                  dashboardFrame.getWidth(),dashboardFrame.getHeight());
     if(area==null){hideInline();return;}
     if(inlineGame==null)inlineGame=new InlinePokeIdle(MainActivity.this,dashboardFrame);
     inlineGame.show(area);
   }catch(Exception e){hideInline();}
 }
 private android.app.Dialog studioPlayerDialog;
 private int playerDp(int dp){return (int)(dp*getResources().getDisplayMetrics().density+.5f);}
 private void openStudioPlayer(String kind,String id,String address){
   if(isFinishing() || isDestroyed() || studioPlayerDialog!=null)return;
   final boolean video="youtube".equals(kind);
   final Uri expected=Uri.parse(address);
   final android.app.Dialog dialog=new android.app.Dialog(this);
   studioPlayerDialog=dialog;
   LinearLayout layout=new LinearLayout(this);
   layout.setOrientation(LinearLayout.VERTICAL);
   layout.setBackgroundColor(bg);
   LinearLayout header=new LinearLayout(this);
   header.setOrientation(LinearLayout.HORIZONTAL);
   TextView title=txt(video?"Vídeo • YouTube":"Prévia • Apple Music",16);
   header.addView(title,new LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1f));
   Button close=new Button(this);close.setText("Fechar");close.setOnClickListener(v->dialog.dismiss());
   header.addView(close);
   layout.addView(header);
   WebView player=new WebView(this);
   // Separate surface: do not attach CortaLiveAndroid or copy the dashboard session.
   player.setBackgroundColor(bg);
   WebSettings ws=player.getSettings();
   ws.setJavaScriptEnabled(true);ws.setDomStorageEnabled(true);
   ws.setAllowFileAccess(false);ws.setAllowContentAccess(false);
   ws.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
   ws.setMediaPlaybackRequiresUserGesture(true);ws.setSupportMultipleWindows(false);
   ws.setCacheMode(WebSettings.LOAD_NO_CACHE);
   CookieManager.getInstance().setAcceptThirdPartyCookies(player,false);
   TextView status=txt("",13);status.setVisibility(View.GONE);
   player.setWebViewClient(new WebViewClient(){
     @Override public boolean shouldOverrideUrlLoading(WebView view,android.webkit.WebResourceRequest req){
       if(!req.isForMainFrame())return false;
       Uri next=req.getUrl();
       return !("https".equals(next.getScheme()) && expected.getHost().equalsIgnoreCase(next.getHost())
         && next.getPort()==-1 && next.getUserInfo()==null && expected.getPath().equals(next.getPath()));
     }
     @Override public void onReceivedError(WebView view, android.webkit.WebResourceRequest req,
           android.webkit.WebResourceError err){
       if(req.isForMainFrame()){status.setText("Não deu para abrir a prévia. Você pode consultar a fonte oficial.");status.setVisibility(View.VISIBLE);}
     }
   });
   int width=getResources().getDisplayMetrics().widthPixels;
   int height=Math.max(playerDp(230),Math.min(playerDp(320),width*9/16));
   layout.addView(player,new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,height));
   layout.addView(status);
   Button origin=new Button(this);origin.setText(video?"Abrir no YouTube":"Abrir no Apple Music");
   origin.setOnClickListener(v->{
     String canonical=video?"https://www.youtube.com/watch?v="+id:"https://music.apple.com/br/song/"+id;
     try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(canonical)));}catch(android.content.ActivityNotFoundException ignored){}
   });
   layout.addView(origin);
   dialog.setContentView(layout);
   dialog.setOnDismissListener(v->{studioPlayerDialog=null; player.stopLoading();player.onPause();layout.removeView(player);player.destroy();});
   dialog.show();
   if(dialog.getWindow()!=null)dialog.getWindow().setLayout(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.WRAP_CONTENT);
   if(video)player.loadUrl(address,java.util.Collections.singletonMap("Referer","https://"+getPackageName()+"/"));
   else player.loadUrl(address);
 }
 @Override protected void onStop(){
   if(studioPlayerDialog!=null)studioPlayerDialog.dismiss();
   super.onStop();
 }
 private boolean localKickScreen(){
    if(web==null||web.getUrl()==null)return false;
    Uri local=Uri.parse(web.getUrl());
    return "http".equals(local.getScheme())&&"127.0.0.1".equals(local.getHost())&&local.getPort()==8766;
 }
 class Bridge {
  @JavascriptInterface public boolean openKickAuthorization(String value){
    if(value==null||value.length()>2300)return false;
    Uri u=Uri.parse(value);
    if(!"https".equals(u.getScheme())||!"id.kick.com".equals(u.getEncodedAuthority())||!"/oauth/authorize".equals(u.getEncodedPath())||u.getFragment()!=null)return false;
    runOnUiThread(()->{
      if(!localKickScreen()||isFinishing()||isDestroyed())return;
      Intent tab=new Intent(Intent.ACTION_VIEW,u).setPackage("com.android.chrome");
      Bundle extras=new Bundle();
      extras.putBinder("android.support.customtabs.extra.SESSION",null);
      tab.putExtras(extras);
      tab.putExtra("android.support.customtabs.extra.TITLE_VISIBILITY",1);
      try{startActivity(tab);}catch(android.content.ActivityNotFoundException ex){
        Toast.makeText(MainActivity.this,"Chrome não disponível para autorizar na Kick.",Toast.LENGTH_LONG).show();
      }
    });
    return true;
  }
  @JavascriptInterface public void updatePokeIdlePane(String geometry){
    if(geometry==null||geometry.length()>256)return;
    runOnUiThread(()->{if(!isFinishing()&&!isDestroyed())syncInline(geometry);});
  }
  @JavascriptInterface public boolean openPokeIdle(){
    if(android.os.Build.VERSION.SDK_INT<28)return false;
    runOnUiThread(()->{
      Intent i=new Intent(MainActivity.this,PokeIdleActivity.class);
      i.addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
      startActivity(i);
    });
    return true;
  }
  @JavascriptInterface public boolean openTikTok(){
    runOnUiThread(()->{
      if(!trustedInlineDashboard()||isFinishing()||isDestroyed())return;
      Intent i=new Intent(MainActivity.this,TikTokActivity.class);
      i.addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT);
      startActivity(i);
    });
    return true;
  }
  @JavascriptInterface public boolean playStudio(String kind,String id){
    final String url=StudioPlayer.url(kind,id);
    if(url==null)return false;
    runOnUiThread(()->openStudioPlayer(kind,id,url));
    return true;
  }

  @JavascriptInterface public String backendName(){return backendName;}
  @JavascriptInterface public boolean isFallback(){return "Termux".equals(backendName)||"Híbrido Termux + VPS".equals(backendName);}
  @JavascriptInterface public String rememberedStreams(){return prefs().getString("active_urls_"+pairingProfile(),"[]");}
  @JavascriptInterface public void rememberActive(String json){
    if(isFallback() || json==null||json.length()>4000)return;
    try{
      JSONArray sources=new JSONArray(json);
      if(sources.length()>3)return;
      for(int i=0;i<sources.length();i++){
        String u=sources.getString(i);
        URL link=new URL(u);
        if(!"https".equalsIgnoreCase(link.getProtocol()))return;
        String host=link.getHost().toLowerCase();
        if(!(host.endsWith(".youtube.com")||host.equals("youtube.com")||host.equals("youtu.be")||host.endsWith(".twitch.tv")||host.equals("twitch.tv")||host.equals("kick.com")||host.endsWith(".kick.com")||host.equals("tiktok.com")||host.endsWith(".tiktok.com")))return;
      }
      prefs().edit().putString("active_urls_"+pairingProfile(),json).apply();
    }catch(Exception ignored){}
  }
  @JavascriptInterface public void backendUnavailable(){runOnUiThread(()->routeBackend());}
  @JavascriptInterface public void openEngineMenu(){runOnUiThread(()->engineMenu());}
  @JavascriptInterface public void openSettings(){runOnUiThread(()->config());}
  @JavascriptInterface public void openCodespaceBrowser(){runOnUiThread(()->openWebCodespaces());}
  @JavascriptInterface public void setLandscape(boolean enabled){
    runOnUiThread(()->setRequestedOrientation(enabled?ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE:ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED));
  }
  @JavascriptInterface public void rememberPairing(String key){
     if(key==null||key.length()<16||key.length()>256)return;
     prefs().edit().putString("key_"+pairingProfile(),key).apply();runOnUiThread(()->ensureNotifications(false));
  }
  @JavascriptInterface public void shareClip(String id){fetchClip(id,false);}
  @JavascriptInterface public void downloadClip(String id){fetchClip(id,true);}
  @JavascriptInterface public boolean deleteManagedCopies(String id){return MainActivity.this.deleteManagedCopies(id);}
 }

 private void injectSavedPairing(WebView view,String url){
   try{
     Uri u=Uri.parse(url), base=Uri.parse(server);
     if(!u.getHost().equalsIgnoreCase(base.getHost())||u.getPort()!=base.getPort())return;
     String key=prefs().getString("key_"+pairingProfile(),"");
     if(key.isEmpty())return;
     // JS on the trusted CortaLive page only; no key is exposed in Android UI.
     String js="(function(){var l=document.getElementById('login');"+
       "var p=document.getElementById('password');"+
       "var f=document.getElementById('loginform');"+
        "var n=0;var timer=setInterval(function(){n++;"+
       "if(l&&!l.classList.contains('hidden')&&p&&f){p.value="+JSONObject.quote(key)+";"+
       "clearInterval(timer);if(f.requestSubmit)f.requestSubmit();else f.dispatchEvent(new Event('submit',{cancelable:true}));}"+
       "if(n>24)clearInterval(timer);},250);})();";
     view.evaluateJavascript(js,null);
   }catch(Exception ignored){}
 }
 private void switchPreference(String preference){
    prefs().edit().putString("preferred",preference).apply();
    routeBackend();
 }
 private void engineMenu(){
   AlertDialog popup=new AlertDialog.Builder(this).create();
   ScrollView sc=new ScrollView(this);
   LinearLayout choices=new LinearLayout(this);
   choices.setOrientation(1);choices.setPadding(24,24,24,24);
   choices.setBackgroundColor(0xff101e30);sc.addView(choices);
   choices.addView(line("Selecionar motor",24,Color.WHITE));
   choices.addView(line("Ativo: "+modeName(preferred())+". O aplicativo não troca de motor sem você escolher.",13,0xffa6b5c7));
   addEngineOption(choices,"📱 Termux local",
      "Principal • captura no celular",()->switchPreference("termux"),popup);
   addEngineOption(choices,"☁️ GitHub Codespaces",
      "Nuvem • exige conexão e chave próprias",()->switchPreference("codespaces"),popup);
   addEngineOption(choices,"🖥️ Computador auxiliar",
      "Processamento no PC configurado",()->switchPreference("pc"),popup);
   addEngineOption(choices,"☁️ VPS Ubuntu",
      "Servidor independente · HTTPS e chave próprios",()->switchPreference("vps"),popup);
   addEngineOption(choices,"🔀 Híbrido Termux + VPS",
      "Captura e render no Termux · análise Gemini na VPS",()->switchPreference("hybrid"),popup);
   addEngineOption(choices,"Configurar análise híbrida",
      "Consentimento e pareamento HTTPS separados",()->hybridSetup(),popup);
   choices.addView(line("CONTROLE DA NUVEM",12,accent));
   addEngineOption(choices,"☁ Abrir Codespaces dentro do app","Editor e instâncias dentro do CortaLive",()->openWebCodespaces(),popup);
   addEngineOption(choices,"Ligar Codespaces",
      "Pode consumir horas do GitHub",()->askCodespace("activate",false),popup);
   addEngineOption(choices,"Desligar Codespaces",
      "Interrompe os trabalhos em execução",()->askCodespace("stop",false),popup);
   addEngineOption(choices,"Configurar endereços",
      "Alterar Codespaces ou computador",()->config(),popup);
   Button dismiss=styledButton("Fechar",false);
   choices.addView(dismiss,new LinearLayout.LayoutParams(-1,52));
   dismiss.setOnClickListener(v->popup.dismiss());
   popup.setView(sc);popup.show();
 }
 private void addEngineOption(LinearLayout box,String title,String description,Runnable action,AlertDialog dialog){
   LinearLayout row=new LinearLayout(this);row.setOrientation(1);row.setPadding(18,12,16,12);
   row.setBackground(surface(0xff1a2b42,0xff35475c,17));
   row.addView(line(title,17,Color.WHITE));
   row.addView(line(description,12,0xffacbbcd));
   LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.bottomMargin=11;
   box.addView(row,lp);
   row.setOnClickListener(v->{dialog.dismiss();action.run();});
 }
 private void askCodespace(String action,boolean create){
  String message;
  if("stop".equals(action))message="Desligar o Codespaces agora? Se houver cortes processando, eles serão interrompidos.";
  else if(create)message="Criar um novo Codespace do CortaLive? O uso pode consumir sua franquia do GitHub e gerar cobranças.";
  else message="Ligar o Codespaces existente agora? O GitHub pode contabilizar horas de computação.";
  new AlertDialog.Builder(this).setTitle("GitHub Codespaces").setMessage(message)
    .setNegativeButton("Cancelar",null)
    .setPositiveButton("Confirmar",(dialog,which)->codespaceRequest(action,create)).show();
 }
 private void codespaceRequest(String action,boolean create){
   new Thread(()->{
      try {
        String local="http://127.0.0.1:8788";
        String cookie=CookieManager.getInstance().getCookie(TERMUX);
        if(cookie==null||!cookie.contains("cortalive_session")){
          runOnUiThread(()->new AlertDialog.Builder(this)
           .setTitle("Parear o Termux")
           .setMessage("Primeiro conecte ao motor Termux e informe a chave exibida em ~/.cortalive-termux/token.txt. Depois volte a Motores para ligar o Codespaces.")
           .setPositiveButton("Conectar Termux",(a,b)->switchPreference("termux"))
           .setNegativeButton("Cancelar",null).show());
          return;
        }
        String path="/api/codespaces/"+("stop".equals(action)?"stop":"activate");
        URL url=new URL(local+path);
        HttpURLConnection connection=(HttpURLConnection)url.openConnection();
        connection.setRequestMethod("POST");
        connection.setDoOutput(true);
        connection.setConnectTimeout(2500);
        connection.setReadTimeout(12000);
        connection.setRequestProperty("Cookie",cookie);
        connection.setRequestProperty("Content-Type","application/json");
        String body="{\"confirm\":true,\"create\":"+(create?"true":"false")+"}";
        try(OutputStream stream=connection.getOutputStream()){stream.write(body.getBytes(StandardCharsets.UTF_8));}
        int code=connection.getResponseCode();
        InputStream stream=code>=400?connection.getErrorStream():connection.getInputStream();
        ByteArrayOutputStream buffer=new ByteArrayOutputStream();
        byte[] bytes=new byte[2048];int len;
        while(stream!=null&&(len=stream.read(bytes))>0&&buffer.size()<16000)buffer.write(bytes,0,len);
        if(stream!=null)stream.close();
        connection.disconnect();
        JSONObject json=new JSONObject(buffer.toString("UTF-8"));
        if(code>=400)throw new Exception(json.optString("error","GitHub recusou a operação"));
        String message=json.optString("message","Solicitação enviada ao GitHub");
        runOnUiThread(()->Toast.makeText(this,message,Toast.LENGTH_LONG).show());
        if(!"stop".equals(action))pollCodespace();
        else switchPreference("termux");
      }catch(Exception ex){
        runOnUiThread(()->Toast.makeText(this,"Codespaces: "+ex.getMessage(),Toast.LENGTH_LONG).show());
      }
   },"cortalive-codespace-action").start();
 }
 private void pollCodespace(){
   new Thread(()->{
     for(int count=0;count<75;count++){
       try{
         Thread.sleep(4000);
         String cookie=CookieManager.getInstance().getCookie(TERMUX);
         if(cookie==null)return;
         HttpURLConnection c=(HttpURLConnection)new URL("http://127.0.0.1:8788/api/codespaces/status").openConnection();
         c.setConnectTimeout(1500);c.setReadTimeout(3000);c.setRequestProperty("Cookie",cookie);
         if(c.getResponseCode()!=200){c.disconnect();return;}
         ByteArrayOutputStream buf=new ByteArrayOutputStream();
         try(InputStream in=c.getInputStream()){
            byte[] bytes=new byte[2048];int n;
            while((n=in.read(bytes))>0&&buf.size()<8192)buf.write(bytes,0,n);
         }
         c.disconnect();
         JSONObject out=new JSONObject(buf.toString("UTF-8"));
         String state=out.optString("state");
         if("ready".equals(state)){
            String url=out.optString("url","");
            if(url.startsWith("https://")&&url.endsWith(".app.github.dev")){
               prefs().edit().putString("codespaces",url).putString("preferred","codespaces").apply();
               runOnUiThread(()->{
                 Toast.makeText(this,"Codespaces ligado. Conectando ao motor...",Toast.LENGTH_LONG).show();
                 routeBackend();
               });
            }
            return;
         }
         if("error".equals(state)||"needs_creation".equals(state)){
            String message=out.optString("message","Não foi possível iniciar o Codespaces");
            runOnUiThread(()->new AlertDialog.Builder(this).setTitle("Codespaces")
             .setMessage(message).setPositiveButton("OK",null).show());
            return;
         }
       }catch(Exception ignored){}
     }
     runOnUiThread(()->Toast.makeText(this,"Confira o andamento do Codespaces no GitHub.",Toast.LENGTH_LONG).show());
   },"cortalive-codespace-poll").start();
 }

 private void rememberManagedMediaUri(String id,Uri uri){
  if(Build.VERSION.SDK_INT<29||uri==null||!"media".equals(uri.getAuthority()))return;
  try{
   String key="managed_media_"+pairingProfile()+"_"+id;
   JSONArray values=new JSONArray(prefs().getString(key,"[]"));
   values.put(uri.toString());
   prefs().edit().putString(key,values.toString()).apply();
  }catch(Exception ignored){}
 }
 private final Object clipTransferLock=new Object();
 private String activeTransferId=null;
 private boolean transferCancelled=false;
 private void checkClipTransfer() throws java.io.IOException {
  synchronized(clipTransferLock){if(transferCancelled)throw new java.io.IOException("Transferência cancelada");}
 }
 private boolean deleteManagedCopies(String id){
  if(id==null||!id.matches("[a-f0-9]{32}"))return false;
  synchronized(clipTransferLock){
   if(id.equals(activeTransferId))transferCancelled=true;
  }
  boolean complete=true;
  File cache=new File(getCacheDir(),id+".mp4");
  if(cache.exists()&&!cache.delete())complete=false;
  if(Build.VERSION.SDK_INT>=29){
   String key="managed_media_"+pairingProfile()+"_"+id;
   try{
    JSONArray values=new JSONArray(prefs().getString(key,"[]"));
    List<Uri> ownedUris=new ArrayList<>();
    for(int i=0;i<values.length();i++){
     String raw=values.optString(i,"");Uri uri=Uri.parse(raw);
     if(!"content".equals(uri.getScheme())||!"media".equals(uri.getAuthority())){complete=false;continue;}
     try(android.database.Cursor cursor=getContentResolver().query(uri,
       new String[]{MediaStore.MediaColumns.DISPLAY_NAME},null,null,null)){
       if(cursor!=null&&cursor.moveToFirst()){
        if(("CortaLive-"+id+".mp4").equals(cursor.getString(0)))ownedUris.add(uri);
        else complete=false;
       }
       // A registered URI already removed by the owner needs no further action.
     }catch(Exception ignored){complete=false;}
    }
    for(Uri uri:ownedUris){
     try{getContentResolver().delete(uri,null,null);}
     catch(SecurityException|IllegalArgumentException ex){
      complete=false;
      if(Build.VERSION.SDK_INT>=30)requestManagedMediaDelete(id,ownedUris);
      else if(Build.VERSION.SDK_INT==29&&ex instanceof RecoverableSecurityException)
       requestManagedMediaDelete(id,(RecoverableSecurityException)ex);
      break;
     }
    }
    if(complete)prefs().edit().remove(key).apply();
   }catch(Exception ex){complete=false;}
  }
  return complete;
 }
 private void requestManagedMediaDelete(String id,RecoverableSecurityException recoverable){
  if(Build.VERSION.SDK_INT!=29)return;
  try{
   prefs().edit().putString("managed_delete_pending",id).apply();
   runOnUiThread(()->{try{startIntentSenderForResult(recoverable.getUserAction().getActionIntent().getIntentSender(),2701,null,0,0,0);}
    catch(IntentSender.SendIntentException ex){prefs().edit().remove("managed_delete_pending").apply();}});
  }catch(Exception ignored){prefs().edit().remove("managed_delete_pending").apply();}
 }
 private void requestManagedMediaDelete(String id,List<Uri> uris){
  if(Build.VERSION.SDK_INT<30||uris.isEmpty())return;
  try{
   PendingIntent request=MediaStore.createDeleteRequest(getContentResolver(),uris);
   prefs().edit().putString("managed_delete_pending",id).apply();
   runOnUiThread(()->{try{startIntentSenderForResult(request.getIntentSender(),2701,null,0,0,0);}
    catch(IntentSender.SendIntentException ex){prefs().edit().remove("managed_delete_pending").apply();}});
  }catch(Exception ignored){prefs().edit().remove("managed_delete_pending").apply();}
 }

 private void clipToast(String message){
  runOnUiThread(()->Toast.makeText(this,message,Toast.LENGTH_LONG).show());
 }
 private void fetchClip(String id,boolean download){
  if(id==null||!id.matches("[a-f0-9]{32}"))return;
  synchronized(clipTransferLock){
   if(activeTransferId!=null){clipToast("Aguarde a transferência atual");return;}
   activeTransferId=id;transferCancelled=false;
  }
  final String origin=server,profile=pairingProfile();
  new Thread(()->{
   HttpURLConnection con=null;
   File part=null;
   Uri pending=null;
   boolean published=false;
   try{
    URL url=new URL(origin+"/api/clips/"+id+"/video");
    con=(HttpURLConnection)url.openConnection();
    con.setInstanceFollowRedirects(false);
    con.setConnectTimeout(15000);con.setReadTimeout(120000);
    String cookies=CookieManager.getInstance().getCookie(origin);
    if(cookies!=null)con.setRequestProperty("Cookie",cookies);
    if(con.getResponseCode()!=200)throw new java.io.IOException("Arquivo não disponível");
    long length=con.getContentLengthLong();
    ClipTransfer.checkLength(length);
    boolean mediaStore=download&&Build.VERSION.SDK_INT>=29;
    File storage=mediaStore?Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS):getCacheDir();
    if(!storage.exists())storage=mediaStore?Environment.getExternalStorageDirectory():getCacheDir();
    ClipTransfer.checkSpace(storage,length);
    clipToast(download?"Baixando clipe…":"Preparando compartilhamento…");
    if(mediaStore){
     ContentValues cv=new ContentValues();
     cv.put(MediaStore.Downloads.DISPLAY_NAME,"CortaLive-"+id+".mp4");
     cv.put(MediaStore.Downloads.MIME_TYPE,"video/mp4");
     cv.put(MediaStore.Downloads.RELATIVE_PATH,Environment.DIRECTORY_DOWNLOADS);
     cv.put(MediaStore.MediaColumns.IS_PENDING,1);
     pending=getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,cv);
     if(pending==null)throw new java.io.IOException("Não foi possível abrir Downloads");
     try(InputStream in=con.getInputStream();OutputStream out=getContentResolver().openOutputStream(pending)){
      if(out==null)throw new java.io.IOException("Não foi possível gravar o vídeo");
      ClipTransfer.copy(in,out,length,storage,this::checkClipTransfer);
     }
     synchronized(clipTransferLock){
      checkClipTransfer();
      if(!profile.equals(pairingProfile()))throw new java.io.IOException("Motor alterado durante a transferência");
      ContentValues ready=new ContentValues();ready.put(MediaStore.MediaColumns.IS_PENDING,0);
      if(getContentResolver().update(pending,ready,null,null)!=1)throw new java.io.IOException("Não foi possível concluir o download");
      rememberManagedMediaUri(id,pending);published=true;
     }
     clipToast("Vídeo salvo em Downloads");
    }else{
     File file=new File(getCacheDir(),id+".mp4");
     part=File.createTempFile(id+"-",".part",getCacheDir());
     try(InputStream in=con.getInputStream();OutputStream out=new java.io.FileOutputStream(part)){
      ClipTransfer.copy(in,out,length,storage,this::checkClipTransfer);
     }
     synchronized(clipTransferLock){
      checkClipTransfer();
      if(!profile.equals(pairingProfile()))throw new java.io.IOException("Motor alterado durante a transferência");
      java.nio.file.Files.move(part.toPath(),file.toPath(),java.nio.file.StandardCopyOption.REPLACE_EXISTING);
     }
     Uri content=Uri.parse("content://"+getPackageName()+".clips/"+id+".mp4");
     Intent send=new Intent(Intent.ACTION_SEND);send.setType("video/mp4");send.putExtra(Intent.EXTRA_STREAM,content);
     send.setClipData(android.content.ClipData.newRawUri("Clipe CortaLive",content));
     send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
     runOnUiThread(()->{try{startActivity(Intent.createChooser(send,download?"Salvar clipe":"Compartilhar clipe"));}
      catch(Exception ex){clipToast("Nenhum aplicativo disponível para receber o vídeo");}});
    }
   }catch(Exception ex){clipToast("Erro: "+ex.getMessage());}
   finally{
    if(con!=null)con.disconnect();
    if(part!=null)part.delete();
    if(pending!=null&&!published){try{getContentResolver().delete(pending,null,null);}catch(Exception ignored){}}
    synchronized(clipTransferLock){activeTransferId=null;transferCancelled=false;}
   }
  },"cortalive-clip-transfer").start();
 }
 @Override protected void onActivityResult(int requestCode,int resultCode,Intent data){
  super.onActivityResult(requestCode,resultCode,data);
  if(requestCode==STUDIO_FILES){
   if(studioFiles==null)return;
   if(resultCode!=Activity.RESULT_OK||data==null||!trustedInlineDashboard()){finishStudioFiles(null);return;}
   java.util.LinkedHashSet<Uri> selected=new java.util.LinkedHashSet<>();
   android.content.ClipData items=data.getClipData();
   if(items!=null){
     for(int i=0;i<items.getItemCount()&&selected.size()<(studioFilesMultiple?(studioGallery?StudioPicker.MAX_GALLERY:50):1);i++){
       Uri uri=items.getItemAt(i).getUri();
       if(allowedStudioFile(uri))selected.add(uri);
     }
   }else if(allowedStudioFile(data.getData()))selected.add(data.getData());
   if(selected.isEmpty())Toast.makeText(this,studioGallery?"Escolha um vídeo ou uma foto JPG, PNG ou WebP.":"Nenhum vídeo, imagem ou áudio compatível foi selecionado",Toast.LENGTH_LONG).show();
   finishStudioFiles(selected.isEmpty()?null:selected.toArray(new Uri[0]));
   return;
  }
  if(requestCode==2701){
   String id=prefs().getString("managed_delete_pending","");
   prefs().edit().remove("managed_delete_pending").apply();
   if(resultCode==Activity.RESULT_OK&&id.matches("[a-f0-9]{32}")){
    if(Build.VERSION.SDK_INT==29){
     boolean removed=deleteManagedCopies(id);
     Toast.makeText(this,removed?"Cópia gerenciada excluída":"O Android ainda não confirmou todas as exclusões",Toast.LENGTH_LONG).show();
    }else{
     String key="managed_media_"+pairingProfile()+"_"+id;
     prefs().edit().remove(key).apply();
     File cache=new File(getCacheDir(),id+".mp4");if(cache.exists())cache.delete();
     Toast.makeText(this,"Exclusão autorizada pelo Android",Toast.LENGTH_LONG).show();
    }
   }
   return;
  }
 }
 @Override public void onBackPressed(){
 if(liveViewportWide&&web!=null){
   clearLiveViewport();
   web.evaluateJavascript("if(window.cortaLiveCloseWide)window.cortaLiveCloseWide()",null);
   return;
 }
 if(inlineGame!=null&&inlineGame.back())return;
 if(customView!=null){web.getWebChromeClient().onHideCustomView();return;}
 if(web!=null&&web.canGoBack())web.goBack();else super.onBackPressed();
}
 @Override protected void onDestroy(){
 finishStudioFiles(null);
 if(Build.VERSION.SDK_INT>=33&&platformBack!=null)getOnBackInvokedDispatcher().unregisterOnBackInvokedCallback(platformBack);
 disposeInline();if(web!=null){web.destroy();web=null;}super.onDestroy();}
}
