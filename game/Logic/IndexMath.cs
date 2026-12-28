namespace Magira.Logic;

/// <summary>Reine Rechenlogik ohne Godot-Abhängigkeit (testbar mit dotnet test).</summary>
public static class IndexMath
{
	/// <summary>Bringt <paramref name="index"/> zyklisch in den Bereich 0..count-1.</summary>
	public static int Wrap(int index, int count)
	{
		if (count <= 0)
			throw new System.ArgumentOutOfRangeException(nameof(count), "count muss > 0 sein.");
		return ((index % count) + count) % count;
	}
}
