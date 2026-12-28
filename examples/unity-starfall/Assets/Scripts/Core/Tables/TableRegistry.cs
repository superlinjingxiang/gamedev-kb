using System.Collections;
using System.Collections.Generic;

namespace Starfall.Core.Tables
{
    /// <summary>
    /// Holds all config tables exported from Tables/*.xlsx as binary blobs.
    /// Appended split files (Tables/_append/&lt;Table&gt;/*.xlsx) are merged by the exporter,
    /// so runtime code only ever sees the merged table.
    /// </summary>
    public sealed class TableRegistry
    {
        private readonly Dictionary<string, object> _tables = new();

        public bool IsReady { get; private set; }

        public IEnumerator LoadAllAsync()
        {
            foreach (var name in TableManifest.Names)
            {
                var blob = TableBlobReader.Read(name);
                if (blob == null)
                {
                    IsReady = false;
                    yield break;
                }
                _tables[name] = blob;
                yield return null;
            }
            IsReady = true;
        }

        public T Get<T>(string name) where T : class => _tables.TryGetValue(name, out var t) ? t as T : null;
    }
}
