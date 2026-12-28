using System.Collections.Generic;
using UnityEngine;

namespace Starfall.UI
{
    /// <summary>
    /// Panel stack. Panels open on a layer (HUD, Window, Popup, Toast); opening a Window hides
    /// the previous Window, Popups stack on top, and Back closes the top-most closable panel.
    /// </summary>
    public sealed class UIRouter : MonoBehaviour
    {
        public enum Layer { Hud = 0, Window = 1, Popup = 2, Toast = 3 }

        [SerializeField] private Transform[] layerRoots = new Transform[4];
        private readonly List<PanelBase> _stack = new();

        public T Open<T>(T prefab, Layer layer, object args = null) where T : PanelBase
        {
            if (layer == Layer.Window)
            {
                var top = FindTop(Layer.Window);
                top?.SetVisible(false);
            }

            var panel = Instantiate(prefab, layerRoots[(int)layer]);
            panel.Layer = layer;
            _stack.Add(panel);
            panel.HandleOpen(args);
            return panel;
        }

        public void Close(PanelBase panel)
        {
            if (!_stack.Remove(panel))
            {
                return;
            }
            panel.HandleClose();
            Destroy(panel.gameObject);
            FindTop(Layer.Window)?.SetVisible(true);
        }

        public bool Back()
        {
            for (var i = _stack.Count - 1; i >= 0; i--)
            {
                if (_stack[i].Closable)
                {
                    Close(_stack[i]);
                    return true;
                }
            }
            return false;
        }

        private PanelBase FindTop(Layer layer)
        {
            for (var i = _stack.Count - 1; i >= 0; i--)
            {
                if (_stack[i].Layer == layer)
                {
                    return _stack[i];
                }
            }
            return null;
        }
    }
}
