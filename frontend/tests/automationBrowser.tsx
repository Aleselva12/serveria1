// Synthetic collection. All transport stays in the test document.
import { createRoot } from "react-dom/client";
import "../src/style.css";
import "../src/v2-theme.css";
import "../src/studio.css";
import "../src/components/system-updates.css";
import Automations from "../src/components/automations/Automations";

const data={
  drafts:["personal","business"].map((area,i)=>({area,id:String(i),title:i?"Ordini clienti":"Avviso personale",version:1,
    schedule:{time:"18:00",enabled:true,mode:"dry_run",days:[0,1,2,3,4]},updated_at:new Date().toISOString()})),
  timezone:"Europe/Rome",damaged:[]
};
window.fetch=async input=>{
  const url=String(input);
  const result=url.endsWith("/overview")?data:url.endsWith("/inventory")?{entries:[],errors:[],scope:"test"}:
    {items:[],devices:[],timezone:data.timezone,nightly:"03:00",active:true,schedules:[]};
  return new Response(JSON.stringify(result),{headers:{"Content-Type":"application/json"}});
};
const find=(selector:string)=>document.querySelector<HTMLElement>(selector);
async function visible(selector:string,content=""){
  for(let i=0;i<80;i++){
    const el=find(selector);
    if(el && el.offsetWidth && el.textContent?.includes(content))return el;
    await new Promise(resolve=>setTimeout(resolve,30));
  }
  throw Error("Assente "+selector+" "+content);
}
async function check(){
  createRoot(find("#root")!).render(<Automations/>);
  await visible(".ac-open","Avviso personale");
  if(document.documentElement.scrollWidth>innerWidth+2)throw Error("Raccolta troppo larga");
  find('[href="#automations/aziendali"]')!.click();
  await visible(".ac-open","Ordini clienti");
  find(".ac-prompt")!.click();
  await visible(".auto-language");
  await new Promise(resolve=>setTimeout(resolve,80));
  if(document.querySelector<HTMLSelectElement>(".auto-language select")?.value!=="business")throw Error("Raccolta cambiata");
  find('[href="#automations/sistema"]')!.click();
  await visible(".auto-main > .auto-practice h2","Routine di sistema");
  find('[href="#automations/personali"]')!.click();
  await visible(".ac-open","Avviso personale");
  find(".ac-create .ac-secondary")!.click();
  await visible(".auto-canvas");
  await visible(".react-flow__node");
  if(document.documentElement.scrollWidth>innerWidth+2)throw Error("Editor troppo largo");
  find('[aria-label="Aggiungi nodo"]')!.click();
  (await visible(".auto-base-blocks button")).click();
  await new Promise(resolve=>setTimeout(resolve,100));
  if(document.querySelectorAll(".react-flow__node").length!==2)throw Error("Avvio duplicato");
  document.body.dataset.test="ok";
}
check().catch(error=>{document.body.dataset.test=String(error);});
