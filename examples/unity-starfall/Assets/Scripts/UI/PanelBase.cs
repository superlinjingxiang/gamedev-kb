using UnityEngine;

namespace Starfall.UI
{
    /// <summary>
    /// Base class of every panel. Subclasses override OnOpen/OnClose and must unsubscribe
    /// every event in OnClose - panels are destroyed, not pooled.
    /// </summary>
    public abstract class PanelBase : MonoBehaviour
    {
        [SerializeField] private bool closable = true;

        public UIRouter.Layer Layer { get; internal set; }
        public bool Closable => closable;

        internal void HandleOpen(object args)
        {
            gameObject.SetActive(true);
            OnOpen(args);
        }

        internal void HandleClose()
        {
            OnClose();
        }

        internal void SetVisible(bool visible) => gameObject.SetActive(visible);

        protected virtual void OnOpen(object args) { }

        protected virtual void OnClose() { }
    }
}
