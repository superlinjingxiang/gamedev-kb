using System.Collections;
using Starfall.Core.Assets;
using Starfall.Core.Scenes;
using Starfall.Core.Tables;
using UnityEngine;

namespace Starfall.Core.Boot
{
    /// <summary>
    /// Single entry point of the client. Lives in the Boot scene and runs once per process.
    /// Order matters: tables -> services -> first scene. Any failure stops the boot and shows
    /// the fatal error screen instead of continuing with half-initialized services.
    /// </summary>
    public sealed class GameBootstrap : MonoBehaviour
    {
        [SerializeField] private string firstScene = "Hangar";

        private IEnumerator Start()
        {
            DontDestroyOnLoad(gameObject);

            // 1. Config tables must be ready before any service reads balance data.
            var tables = new TableRegistry();
            yield return tables.LoadAllAsync();
            if (!tables.IsReady)
            {
                FatalErrorScreen.Show("tables_load_failed");
                yield break;
            }

            // 2. Register services in dependency order.
            var services = ServiceHub.Create();
            services.Register(tables);
            services.Register(new AssetLoader());
            services.Register(new SceneFlow(services.Get<AssetLoader>()));

            // 3. Enter the first gameplay scene through SceneFlow (never SceneManager directly).
            yield return services.Get<SceneFlow>().WarpTo(firstScene);
        }

        private void OnApplicationQuit()
        {
            ServiceHub.Current?.DisposeAll();
        }
    }
}
