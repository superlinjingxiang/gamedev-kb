using System;
using System.Collections;
using Starfall.Core.Assets;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Starfall.Core.Scenes
{
    /// <summary>
    /// Scene transitions ("warps"). Shows the loading screen, releases assets owned by the
    /// previous scene, loads the next scene additively and only then hides the loading screen.
    /// </summary>
    public sealed class SceneFlow : IDisposable
    {
        public event Action<string> WarpStarted;
        public event Action<string> WarpCompleted;

        private readonly AssetLoader _assets;
        private string _current;
        private bool _busy;

        public SceneFlow(AssetLoader assets) => _assets = assets;

        public IEnumerator WarpTo(string sceneName)
        {
            if (_busy)
            {
                Debug.LogWarning($"Warp to {sceneName} ignored: another warp is running");
                yield break;
            }

            _busy = true;
            WarpStarted?.Invoke(sceneName);
            LoadingScreen.Show();

            if (!string.IsNullOrEmpty(_current))
            {
                _assets.ReleaseScope(_current);
                yield return SceneManager.UnloadSceneAsync(_current);
            }

            yield return SceneManager.LoadSceneAsync(sceneName, LoadSceneMode.Additive);
            SceneManager.SetActiveScene(SceneManager.GetSceneByName(sceneName));
            _current = sceneName;

            LoadingScreen.Hide();
            _busy = false;
            WarpCompleted?.Invoke(sceneName);
        }

        public void Dispose()
        {
            WarpStarted = null;
            WarpCompleted = null;
        }
    }
}
