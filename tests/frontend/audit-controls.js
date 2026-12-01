// Shared by browser event recording and the static HTML inventory.
function controlSelector(node){
  if(node.id)return '#'+node.id;
  const parent=node.parentElement;
  if(!parent)return node.tagName.toLowerCase();
  const siblings=[...parent.children].filter(s=>s.tagName===node.tagName);
  return controlSelector(parent)+' > '+node.tagName.toLowerCase()+':nth-of-type('+(siblings.indexOf(node)+1)+')';
}
module.exports={controlSelector};
