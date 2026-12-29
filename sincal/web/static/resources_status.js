// Read-only polling; downloads remain an explicit action in the synchronizer.
export function createResourcePoller({api,notify,isBusy=()=>false,setTimer=setTimeout,clearTimer=clearTimeout}){
  let running=false,inFlight=false,timer=null;
  const notified=new Set();
  async function check(){
    if(!running||inFlight)return;
    inFlight=true;
    try{
      const status=await api('resources/status');
      const revision=status.source_commit||status.tree_sha;
      const updates=status.changed>0||status.removed>0;
      const noticeKey=revision+(updates?':resources':':activation');
      if(running&&status.available&&revision&&(updates||status.cad_activation_pending)&&!isBusy()&&!notified.has(noticeKey)){
        notify(updates
          ?'Hay recursos SINCAL actualizados. En Home → Sincronizador pulsa Comprobar recursos para revisarlos.'
          :'Los archivos SINCAL están al día, pero queda pendiente completar la integración CAD. En Home → Sincronizador pulsa Comprobar recursos para reintentar.');
        notified.add(noticeKey);
      }
    }catch{
      // A disconnected workstation keeps its local resources and remains usable.
    }finally{
      inFlight=false;
      if(running)timer=setTimer(check,60000);
    }
  }
  return {
    start(){if(running)return;running=true;return check();},
    stop(){running=false;if(timer!==null)clearTimer(timer);timer=null;},
  };
}
