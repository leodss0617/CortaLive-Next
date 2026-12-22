package br.com.cortalive.next;
import java.io.*;

public final class ClipTransferTest {
 static final long MIB=1024L*1024;
 static class Generated extends InputStream {
  long remaining;
  Generated(long n){remaining=n;}
  public int read(){if(remaining==0)return -1;remaining--;return 0;}
  public int read(byte[] b,int off,int len){
   if(remaining==0)return -1;
   int count=(int)Math.min(remaining,len);remaining-=count;return count;
  }
 }
 static class Sink extends OutputStream {
  long written=0;
  public void write(int value){written++;}
  public void write(byte[] b,int off,int len){written+=len;}
 }
 interface Test {void run() throws IOException;}
 static void rejected(Test test)throws IOException{
  try{test.run();throw new AssertionError("Expected IOException");}catch(IOException ok){}
 }
 static void check(boolean condition){if(!condition)throw new AssertionError();}
 public static void main(String[] args)throws IOException{
  File storage=new File(args[0]);
  check(ClipTransfer.MAX_BYTES==2048*MIB);
  for(long n:new long[]{201*MIB,600*MIB,700*MIB,1024*MIB,2048*MIB}){
   Sink sink=new Sink();
   check(ClipTransfer.copy(new Generated(n),sink,n,storage,()->{})==n);
   check(sink.written==n);
  }
  Sink unknown=new Sink();
  check(ClipTransfer.copy(new Generated(700*MIB),unknown,-1,storage,()->{})==700*MIB);
  rejected(()->ClipTransfer.copy(new Generated(1024),new Sink(),2048,storage,()->{}));
  rejected(()->ClipTransfer.copy(new Generated(2048),new Sink(),1024,storage,()->{}));
  rejected(()->ClipTransfer.copy(new Generated(0),new Sink(),-1,storage,()->{}));
  rejected(()->ClipTransfer.copy(new Generated(2048*MIB+1),new Sink(),-1,storage,()->{}));
  rejected(()->ClipTransfer.checkLength(2048*MIB+1));
  rejected(()->ClipTransfer.copy(new Generated(1024),new Sink(),1024,storage,()->{throw new IOException("cancelled");}));
  System.out.println("TRANSFER_TESTS_OK: 201, 600, 700, 1024 and 2048 MiB; unknown length; incomplete, overflow, cancellation rejected");
 }
}
