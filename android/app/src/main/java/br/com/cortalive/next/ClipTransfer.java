package br.com.cortalive.next;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;

/** Streaming transfer, no full-video allocation; sizes are 64-bit. */
final class ClipTransfer {
 static final long MAX_BYTES=2L*1024*1024*1024;
 private static final long RESERVE=128L*1024*1024;
 interface Check { void run() throws IOException; }
 static void checkLength(long length) throws IOException {
  if(length>MAX_BYTES)throw new IOException("Clipe acima de 2 GB");
  if(length==0)throw new IOException("Vídeo vazio");
 }
 static void checkSpace(File storage,long length) throws IOException {
  long free=storage.getUsableSpace();
  long needed=length>0?length:65536;
  if(free<needed+RESERVE)throw new IOException("Espaço insuficiente no celular");
 }
 static long copy(InputStream in,OutputStream out,long length,File storage,Check check) throws IOException {
  checkLength(length);
  byte[] buffer=new byte[65536];
  long copied=0,nextSpaceCheck=0;
  int n;
  while((n=in.read(buffer))!=-1){
   check.run();
   if(n==0)continue;
   if(copied>MAX_BYTES-n)throw new IOException("Clipe acima de 2 GB");
   if(length>=0&&copied>length-n)throw new IOException("Tamanho recebido diferente do informado");
   if(copied>=nextSpaceCheck){
    checkSpace(storage,0);
    nextSpaceCheck=copied+8L*1024*1024;
   }
   out.write(buffer,0,n);copied+=n;
  }
  check.run();
  if(copied==0||(length>=0&&copied!=length))throw new IOException("Transferência incompleta");
  out.flush();return copied;
 }
}
