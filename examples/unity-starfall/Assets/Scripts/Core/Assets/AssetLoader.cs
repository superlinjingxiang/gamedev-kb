using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.AddressableAssets;
using UnityEngine.ResourceManagement.AsyncOperations;

namespace Starfall.Core.Assets
{
    /// <summary>
    /// Thin Addressables wrapper with reference counting and ownership scopes.
    /// Every handle belongs to a scope (usually a scene name); releasing the scope releases
    /// all handles so warps cannot leak assets.
    /// </summary>
    public sealed class AssetLoader : IDisposable
    {
        private readonly Dictionary<string, List<AsyncOperationHandle>> _scopes = new();
        private readonly Dictionary<string, int> _refCounts = new();

        public async Task<T> LoadAsync<T>(string address, string scope) where T : UnityEngine.Object
        {
            var handle = Addressables.LoadAssetAsync<T>(address);
            await handle.Task;
            if (handle.Status != AsyncOperationStatus.Succeeded)
            {
                Debug.LogError($"Asset load failed: {address}");
                Addressables.Release(handle);
                return null;
            }

            if (!_scopes.TryGetValue(scope, out var list))
            {
                list = new List<AsyncOperationHandle>();
                _scopes[scope] = list;
            }
            list.Add(handle);
            _refCounts[address] = _refCounts.TryGetValue(address, out var n) ? n + 1 : 1;
            return handle.Result;
        }

        public void ReleaseScope(string scope)
        {
            if (!_scopes.TryGetValue(scope, out var list))
            {
                return;
            }
            foreach (var handle in list)
            {
                Addressables.Release(handle);
            }
            _scopes.Remove(scope);
        }

        public void Dispose()
        {
            foreach (var scope in new List<string>(_scopes.Keys))
            {
                ReleaseScope(scope);
            }
        }
    }
}
