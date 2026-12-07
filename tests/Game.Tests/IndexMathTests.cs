using Magira.Logic;
using Xunit;

namespace Game.Tests;

public class IndexMathTests
{
	[Theory]
	[InlineData(0, 3, 0)]
	[InlineData(2, 3, 2)]
	[InlineData(3, 3, 0)]
	[InlineData(-1, 3, 2)]
	[InlineData(-4, 3, 2)]
	public void Wrap_liefert_Index_im_Bereich(int index, int count, int expected)
	{
		Assert.Equal(expected, IndexMath.Wrap(index, count));
	}

	[Fact]
	public void Wrap_wirft_bei_count_null()
	{
		Assert.Throws<ArgumentOutOfRangeException>(() => IndexMath.Wrap(1, 0));
	}
}
